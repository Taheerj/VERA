from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from vera.plugins.runner import run_plugin
from vera.tools.web import search_web


def _quiet(text: str) -> bool:
    token = text.strip().strip("\"'")
    return not token or token.upper() == "SKIP" or token.upper().startswith("SKIP.")


def is_due(check, now: datetime) -> bool:
    created = datetime.fromisoformat(check["created_at"])
    last = datetime.fromisoformat(check["last_fired_at"]) if check["last_fired_at"] else None
    if check["cadence"] == "interval":
        minutes = int(check["interval_minutes"] or 60)
        anchor = last or created
        return now >= anchor + timedelta(minutes=minutes)
    if check["cadence"] == "weekdays" and now.weekday() >= 5:
        return False
    clock = check["time_local"] or "08:00"
    hour, minute = (int(part) for part in clock.split(":", 1))
    scheduled = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now < scheduled:
        return False
    if last is not None and last.date() == now.date():
        return False
    if created.date() == now.date() and created > scheduled:
        return False
    return True


class Scheduler:
    def __init__(self, db, speaker, plugins_path: Path, reflect=None, on_report=None):
        self.db = db
        self.speaker = speaker
        self.plugins_path = plugins_path
        self.reflect = reflect
        self.on_report = on_report

    def tick(self, now: datetime | None = None) -> list[str]:
        now = now or datetime.now().astimezone()
        spoken: list[str] = []
        stamp = now.isoformat(timespec="seconds")
        for reminder in self.db.due_reminders(stamp):
            text = f"Reminder: {reminder['text']}"
            self.db.fire_reminder(reminder["id"], stamp)
            self.speaker.speak(text)
            spoken.append(text)
        for check in self.db.active_checks():
            if not is_due(check, now):
                continue
            expects = bool(check["expects"])
            self.db.mark_check_fired(check["id"], stamp, awaiting=expects)
            if check["tool_name"]:
                text = self._run_tool(check["tool_name"])
            else:
                text = self._consider(check)
            if _quiet(text):
                self._note_decision(f"Stayed quiet about {check['name']}: {check['prompt']}")
                continue
            self._note_decision(f"Spoke for {check['name']}: {text}")
            self.speaker.speak(text)
            spoken.append(text)
        for job in self.db.pending_jobs():
            text = self._run_job(job)
            if text:
                self.speaker.speak(text)
                spoken.append(text)
        return spoken

    def report(self, now: datetime | None = None) -> str:
        now = now or datetime.now().astimezone()
        checks = self.db.active_checks()
        due = [check["name"] for check in checks if is_due(check, now)]
        waiting = []
        for check in checks:
            if check["name"] in due:
                continue
            when = check["time_local"] or f"every {check['interval_minutes']} minutes"
            waiting.append(f"{check['name']} ({check['cadence']} {when})")
        reminders = self.db.due_reminders(now.isoformat(timespec="seconds"))
        jobs = self.db.pending_jobs()
        parts = [now.strftime("%H:%M")]
        if due:
            parts.append("due " + ", ".join(due))
        if waiting:
            parts.append("waiting " + ", ".join(waiting))
        if not checks:
            parts.append("no checks")
        if reminders:
            parts.append(f"{len(reminders)} reminder{'s' if len(reminders) != 1 else ''}")
        if jobs:
            parts.append(f"{len(jobs)} job{'s' if len(jobs) != 1 else ''}")
        if not due and not reminders and not jobs:
            parts.append("nothing to say")
        return "schedule  " + ", ".join(parts)

    def _consider(self, check) -> str:
        text = str(check["prompt"])
        if self.reflect is None:
            return text
        try:
            decided = self.reflect(check)
        except Exception:
            return text
        if decided is None:
            return text
        return str(decided)

    def _note_decision(self, text: str) -> None:
        from vera.memory.journal import record

        record(self.db, "decided", text)

    def _run_tool(self, name: str) -> str:
        rows = self.db.query(
            "SELECT path, enabled FROM plugins WHERE name = ?",
            (name,),
        )
        if not rows or not rows[0]["enabled"]:
            return f"The {name} tool is not available."
        path = Path(rows[0]["path"])
        if not path.exists():
            self.db.disable_plugin(name)
            return f"The {name} tool is missing, so I disabled it."
        result = run_plugin(path, {}, self.db.path)
        return str(result.get("text") or f"{name} finished.")

    def _run_job(self, job) -> str:
        self.db.claim_job(job["id"])
        try:
            payload = json.loads(job["payload"])
            query = str(payload.get("query") or "")
            hits = search_web(query)
            if not hits:
                text = f"I looked up {query} and didn't find a clear answer."
            else:
                text = f"I looked up {query}. {hits[0]['text']}"
            self.db.finish_job(job["id"], "done", text)
            return text
        except Exception as exc:
            text = f"I couldn't finish that lookup. {exc}"
            self.db.finish_job(job["id"], "failed", text)
            return text

    def loop(self, stop, interval: float = 2.0) -> None:
        from vera.activity import note

        while not stop.is_set():
            try:
                note(self.report())
                if self.on_report is not None:
                    self.on_report()
                self.tick()
            except Exception as exc:
                note(f"schedule  error {exc}")
            stop.wait(interval)
