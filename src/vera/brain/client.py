from __future__ import annotations

import json
import subprocess
import sys
import threading

from vera.brain.protocol import BrainCrash, BrainResult, BrainUnavailable, parse_response
from vera.config import Config


class BrainClient:
    """Talks to the model in a child process so a GPU fault stays there."""

    def __init__(self, config: Config):
        self.config = config
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self.ready = False
        self.error = ""
        self._loading = False
        self._stderr = ""
        self._log_thread: threading.Thread | None = None
        self._strata_model = ""

    def close(self) -> None:
        with self.lock:
            self._stop()

    def count(self, text: str) -> int | None:
        if self.config.profile.runtime == "strata":
            return None
        if not self.ready:
            return None
        try:
            payload = self._rpc({"cmd": "count", "text": text}, timeout=30)
        except (BrainCrash, BrainUnavailable):
            return None
        value = payload.get("tokens")
        return int(value) if isinstance(value, int) else None

    def complete(self, messages: list[dict], max_tokens: int) -> BrainResult:
        if self.config.profile.runtime == "strata":
            limit = 4096 if max_tokens < 0 else max_tokens
            return self._complete_strata(messages, limit)
        if not self.ready:
            if not self._loading:
                self.ensure()
            if not self.ready:
                raise BrainUnavailable(self.error or "The model is still loading.")
        with self.lock:
            if not self.ready:
                raise BrainUnavailable(self.error or "The model is still loading.")
            try:
                payload = self._rpc(
                    {"cmd": "complete", "messages": messages, "max_tokens": max_tokens},
                    timeout=900 if max_tokens < 0 else 180,
                )
            except BrainCrash:
                self._stop()
                raise
            if payload.get("error"):
                raise BrainCrash(str(payload["error"]))
            return parse_response(str(payload.get("text") or ""))

    def restart(self) -> None:
        with self.lock:
            if self._loading:
                return
            self._stop()
        self.ensure()

    def ensure(self) -> None:
        if self.config.profile.runtime == "strata":
            self._ensure_strata()
            return
        with self.lock:
            if self._loading or (self.proc is not None and self.proc.poll() is None):
                return
            self._loading = True
        try:
            self._ensure()
        finally:
            with self.lock:
                self._loading = False

    def _ensure_strata(self) -> None:
        from vera.activity import note
        from vera.brain.strata import choose_model, endpoint, probe

        url = endpoint()
        ready, error, names = probe(url)
        self.ready = ready
        self.error = error
        if ready:
            self._strata_model = choose_model(self.config.profile.model, names)
            note(f"listening  Strata is ready with {self._strata_model}")
            return
        note(f"thinking  model is not available. {error}")

    def _complete_strata(self, messages: list[dict], max_tokens: int) -> BrainResult:
        from vera.brain.strata import complete, endpoint

        if not self.ready:
            self._ensure_strata()
        if not self.ready:
            raise BrainUnavailable(self.error or "Strata is not answering.")
        text = complete(
            endpoint(),
            self._strata_model or self.config.profile.model,
            messages,
            max_tokens,
            timeout=600 if max_tokens > 512 else 180,
        )
        return parse_response(text)

    def _ensure(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            return
        self._stop()
        from vera.activity import note
        from vera.process import child_env

        profile = self.config.profile
        note("thinking  Downloading the model")
        env = child_env()
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "vera.brain.worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            cwd=str(self.config.root),
        )
        profile = self.config.profile
        self._write({"cmd": "load", "runtime": profile.runtime, "model": profile.model, "context_tokens": profile.context_tokens, "n_gpu_layers": profile.n_gpu_layers, "fallback_model": profile.fallback_model})
        self._stderr = ""
        self._log_thread = threading.Thread(target=self._drain_stderr, name="vera-model-log", daemon=True)
        self._log_thread.start()
        try:
            line = self._read_until_ready()
        except Exception as exc:
            self._stop()
            self.ready = False
            self.error = str(exc)
            note(f"thinking  model is not available. {self.error}")
            return
        if not line:
            if self._log_thread is not None:
                self._log_thread.join(timeout=1)
            err = self._stderr.strip()[:500]
            self._stop()
            self.ready = False
            self.error = err or "The model process exited before it was ready."
            note(f"thinking  model is not available. {self.error}")
            return
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            self._stop()
            self.ready = False
            self.error = line[:500]
            note(f"thinking  model is not available. {self.error}")
            return
        self.ready = bool(payload.get("ready"))
        self.error = str(payload.get("error") or "")
        if self.ready:
            note("listening  model is ready")
        else:
            note(f"thinking  model is not available. {self.error or 'it did not start'}")

    def _read_until_ready(self) -> str:
        from vera.activity import note

        while self.proc is not None and self.proc.stdout is not None:
            line = self.proc.stdout.readline()
            if not line:
                return ""
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                return line
            progress = payload.get("progress")
            if progress:
                note(str(progress))
                continue
            return line
        return ""

    def _drain_stderr(self) -> None:
        proc = self.proc
        if proc is None or proc.stderr is None:
            return
        chunks: list[str] = []
        try:
            for line in proc.stderr:
                chunks.append(line)
                if sum(len(part) for part in chunks) > 4000:
                    chunks = chunks[-20:]
        except Exception:
            return
        self._stderr = "".join(chunks)

    def _rpc(self, payload: dict, timeout: int) -> dict:
        if self.proc is None or self.proc.poll() is not None or self.proc.stdin is None or self.proc.stdout is None:
            raise BrainCrash("The model process is not running.")
        self._write(payload)
        line = self._read_line(timeout)
        if self.proc.poll() is not None:
            raise BrainCrash(self.error or "The model process stopped.")
        if not line:
            raise BrainCrash("The model process returned nothing.")
        try:
            return json.loads(line)
        except json.JSONDecodeError as exc:
            raise BrainCrash(line[:300]) from exc

    def _write(self, payload: dict) -> None:
        if self.proc is None or self.proc.stdin is None:
            raise BrainCrash("The model process is not running.")
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()

    def _read_line(self, timeout: int) -> str:
        if self.proc is None or self.proc.stdout is None:
            return ""
        holder: dict[str, str] = {}

        def read() -> None:
            assert self.proc is not None and self.proc.stdout is not None
            holder["line"] = self.proc.stdout.readline()

        thread = threading.Thread(target=read, daemon=True)
        thread.start()
        thread.join(timeout)
        if thread.is_alive():
            self._stop()
            raise BrainCrash("The model timed out.")
        return holder.get("line", "")

    def _stop(self) -> None:
        proc = self.proc
        self.proc = None
        self.ready = False
        if proc is None:
            return
        if proc.poll() is None:
            proc.kill()
        try:
            proc.wait(timeout=2)
        except Exception:
            pass
