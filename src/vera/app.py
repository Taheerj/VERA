from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime

from vera.activity import enable, note, publish
from vera.config import load_config
from vera.console import console_loop, stdin_is_terminal
from vera.context.assemble import Counter
from vera.memory.db import Database
from vera.memory.embed import make_embedder
from vera.perception import Perception
from vera.process import acquire_pid, install_signal_cleanup, release_pid, restart_process
from vera.cognition.persona import levels
from vera.cognition.scheduler import Scheduler, is_due
from vera.tools.build import build_registry
from vera.tools.registry import ToolContext
from vera.tray import Status, run_tray
from vera.turn import handle_utterance
from vera.voice.clips import SpeechClips
from vera.voice.listener import Listener
from vera.voice.tts import Speaker

log = logging.getLogger("vera")


def _model_label(model: str) -> str:
    name = model.replace("\\", "/").rsplit("/", 1)[-1]
    if name.lower().endswith(".gguf"):
        name = name[:-5]
    for token in ("InterimLabs-", "-MLX-4bit", "-mlx-4bit"):
        name = name.replace(token, "")
    return name or model


class App:
    def __init__(self, headless: bool | None = None):
        self.config = load_config()
        self.root = self.config.root
        self.db = Database(self.config.db_path)
        self.db.seed_foods()
        self.embedder = make_embedder()
        self.ctx = ToolContext(self.db, self.embedder, self.root, self.config.plugins_path)
        self.registry = build_registry(self.ctx)
        self.clips = SpeechClips(self.root / "data" / "speech")
        self.speaker = Speaker(self.config.voice, self.root / "models", clips=self.clips, on_clip=self.on_clip)
        self.status = Status()
        self.stop = threading.Event()
        self.brain = None
        self.counter = Counter()
        self._status_json = ""
        self._status_lock = threading.Lock()
        self.scheduler = Scheduler(
            self.db,
            self._terminal_speaker(),
            self.config.plugins_path,
            reflect=self._reflect_check,
            on_report=self._publish_status,
        )
        self.listener = Listener(
            self.config.wake_phrase,
            self.on_text,
            self.speaker,
            self.config.hotkey,
            on_overheard=self.on_overheard,
        )
        self.perception = Perception()
        self.headless = headless if headless is not None else os.environ.get("VERA_HEADLESS") == "1"
        self._turn_lock = threading.Lock()

    def _terminal_speaker(self):
        app = self

        class Wrapped:
            def speak(self, text: str) -> None:
                app.deliver(text)

            def interrupt(self) -> None:
                app.speaker.interrupt()

        return Wrapped()

    def deliver(self, text: str) -> str:
        visible = text.strip()
        if not visible:
            return ""
        print(f"vera> {visible}", flush=True)
        publish("reply", visible)
        self.status.set("speaking")
        try:
            self.speaker.speak(visible)
        finally:
            self.status.set("listening")
        return visible

    def on_clip(self, clip: dict) -> None:
        publish("speech", json.dumps(clip, ensure_ascii=False))

    def on_persona(self, payload: dict) -> dict:
        from vera.cognition.persona import save_levels

        saved = save_levels(self.db, payload or {})
        self._publish_status()
        return saved

    def on_text(self, text: str, heard: bool = False) -> str:
        with self._turn_lock:
            publish("user", text.strip())
            self.status.set("thinking", text)
            try:
                brain = self._brain()
                spoken = handle_utterance(
                    self.db,
                    self.embedder,
                    self.registry,
                    text,
                    brain=brain,
                    config=self.config,
                    counter=self._counter(),
                    heard=heard,
                )
            except Exception as exc:
                log.exception("turn failed")
                spoken = f"I kept what you said. {exc}"
            self.deliver(spoken)
            if spoken.startswith("I'm restarting to load the new tool."):
                if self.brain is not None:
                    self.brain.close()
                restart_process(self.root)
            return spoken

    def on_overheard(self, text: str) -> None:
        with self._turn_lock:
            from vera.cognition.overhear import consider

            brain = self.brain if self.brain is not None and self.brain.ready else None
            try:
                spoken = consider(
                    self.db,
                    self.embedder,
                    self.registry,
                    text,
                    brain=brain,
                )
            except Exception:
                log.exception("overhear failed")
                return
            if not spoken:
                return
            from vera.cognition.overhear import ForHer

            publish("user", text.strip())
            if isinstance(spoken, ForHer):
                self.status.set("thinking", text)
                try:
                    reply = handle_utterance(
                        self.db,
                        self.embedder,
                        self.registry,
                        text,
                        brain=brain,
                        heard=True,
                        config=self.config,
                        counter=self._counter(),
                    )
                except Exception as exc:
                    log.exception("turn failed")
                    reply = f"I kept what you said. {exc}"
                self.deliver(reply)
                if reply.startswith("I'm restarting to load the new tool."):
                    if self.brain is not None:
                        self.brain.close()
                    restart_process(self.root)
                return
            self.deliver(spoken)

    def _start_model(self) -> None:
        threading.Thread(target=self._warm_model, name="vera-model", daemon=True).start()

    def _warm_model(self) -> None:
        if os.environ.get("VERA_NO_BRAIN") != "1":
            try:
                brain = self._brain()
                if brain is not None:
                    brain.ensure()
            except Exception as exc:
                note(f"thinking  model is not available. {exc}")
            self._publish_status()
        try:
            self.speaker.warm()
        except Exception:
            log.exception("voice warmup failed")
        try:
            note("listening  preparing a clearer ear")
            self.listener._transcriber.warm()
            note("listening  ear ready")
        except Exception as exc:
            note(f"listening  ear is not ready ({exc})")

    def _publish_status(self) -> None:
        try:
            payload = json.dumps(self._status_body(), sort_keys=True, ensure_ascii=False)
        except Exception:
            log.exception("could not build the window status")
            return
        with self._status_lock:
            if payload == self._status_json:
                return
            self._status_json = payload
        publish("status", payload)

    def _status_body(self) -> dict:
        brain = self.brain
        if brain is not None and brain.ready:
            state = "ready"
        elif brain is not None and brain.error:
            state = "unavailable"
        elif brain is not None:
            state = "loading"
        else:
            state = "starting"
        sec = {"ready": "1.0", "loading": "0.4", "starting": "0.4", "unavailable": "-1.0"}[state]
        now = datetime.now().astimezone()
        checks = []
        for check in self.db.active_checks():
            when = check["time_local"] or f"every {check['interval_minutes']} min"
            checks.append(
                {
                    "name": str(check["name"]),
                    "when": str(when),
                    "state": "due" if is_due(check, now) else "waiting",
                }
            )
        checks.sort(key=lambda item: (item["state"] != "due", item["name"].lower()))
        start, end = self.db.today_bounds(now)
        hits = []
        for meal in self.db.meals_between(start, end)[:4]:
            names = ", ".join(item["name"] for item in meal["items"]) or (meal["meal"] or "meal")
            hits.append(
                {
                    "kind": "meal",
                    "name": meal["meal"] or "meal",
                    "detail": f"{names} · {meal['kcal']} kcal",
                    "strength": max(8, min(100, int(meal["kcal"] / 12) or 8)),
                }
            )
        if not hits:
            hits.append({"kind": "meal", "name": "meals", "detail": "none logged", "strength": 0})
        weight = self.db.latest_weight()
        if weight:
            hits.append(
                {
                    "kind": "weight",
                    "name": "weight",
                    "detail": f"{float(weight['kg']):g} kg",
                    "strength": 78,
                }
            )
        else:
            hits.append({"kind": "weight", "name": "weight", "detail": "none logged", "strength": 0})
        for fact in self.db.facts(3):
            text = " ".join(str(fact["text"]).split())
            if not text:
                continue
            hits.append(
                {
                    "kind": "note",
                    "name": "note",
                    "detail": text[:90],
                    "strength": 92 if fact["pinned"] else 48,
                }
            )
        context = int(self.config.profile.context_tokens)
        return {
            "profile": self.config.profile.name,
            "model": _model_label(self.config.profile.model),
            "model_state": state,
            "sec": sec,
            "voice": self.config.voice,
            "wake": self.config.wake_phrase,
            "context": context,
            "input_budget": int(self.config.input_budget),
            "reply_budget": int(self.config.reply_tokens),
            "checks": checks,
            "hits": hits,
            "temper": self.db.meta("mood") or "steady",
            "persona": levels(self.db),
        }

    def _brain(self):
        if os.environ.get("VERA_NO_BRAIN") == "1":
            return None
        if self.brain is None:
            from vera.brain.client import BrainClient

            self.brain = BrainClient(self.config)
        return self.brain

    def _counter(self):
        brain = self.brain
        if brain is None or not getattr(brain, "ready", False):
            return self.counter

        class ModelCounter:
            def count(self, text: str) -> int:
                counted = brain.count(text)
                if counted is None:
                    return self_counter.count(text)
                return counted

        self_counter = self.counter
        return ModelCounter()

    def _open_window(self) -> None:
        from vera.web.server import serve

        port = serve(self.on_text, self.stop, on_persona=self.on_persona, clips=self.clips)
        url = f"http://127.0.0.1:{port}"
        note(f"listening  window at {url}")
        print(f"VERA  {url}", flush=True)
        if os.environ.get("VERA_NO_BROWSER") == "1":
            return
        import webbrowser

        try:
            webbrowser.open(url)
        except Exception:
            log.exception("could not open the window")

    def _reflect_check(self, check):
        from vera.cognition.reflect import decide

        brain = self.brain if self.brain is not None and self.brain.ready else None
        return decide(self.db, self.embedder, brain, check)

    def run(self) -> None:
        from vera.activity import keep
        from vera.memory.journal import record

        enable()
        keep(lambda kind, text: record(self.db, kind, text))
        acquire_pid(self.root)
        install_signal_cleanup(self.root)
        note(f"started  {self.config.profile.name}, database {self.config.db_path.name}")
        self._open_window()
        for problem in getattr(self.registry, "load_problems", []):
            self.deliver(problem)
        note("listening  I'm listening, and I'll keep what matters")
        self._publish_status()
        self._start_model()
        threading.Thread(target=self.scheduler.loop, args=(self.stop,), daemon=True).start()
        threading.Thread(target=self.listener.loop, args=(self.stop,), daemon=True).start()
        if stdin_is_terminal():
            threading.Thread(
                target=console_loop,
                args=(self.stop, self.on_text),
                daemon=True,
            ).start()
        try:
            if self.headless:
                while not self.stop.is_set():
                    self.stop.wait(0.5)
            else:
                run_tray(self.status, self.stop)
        finally:
            self.stop.set()
            note("stopped")
            if self.brain is not None:
                self.brain.close()
            release_pid(self.root)
            self.db.close()
