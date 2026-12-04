from __future__ import annotations

from datetime import datetime

from vera.memory.calendar import STATUSES, parse_clock, parse_day
from vera.memory.journal import record
from vera.tools.registry import Registry, Tool


def register(registry: Registry) -> None:
    ctx = registry.ctx

    def add_event(args: dict) -> dict:
        title = " ".join(str(args.get("title") or "").split())
        if not title:
            return {"text": "What should I put on the calendar?"}
        moment = datetime.now().astimezone()
        try:
            day = parse_day(str(args.get("day") or "today"), moment).isoformat()
            clock = parse_clock(args.get("time_local"))
        except (TypeError, ValueError):
            return {"text": "Give me a day like today or 2026-12-02, and a time like 15:30."}
        note = " ".join(str(args.get("note") or "").split()) or None
        event_id = ctx.db.add_calendar(day, title, clock, note)
        when = f"{day} {clock}" if clock else day
        record(ctx.db, "learned", f"Calendar: {when} {title}")
        return {"text": f"I put {title} on the calendar for {when}.", "id": event_id}

    def mark_event(args: dict) -> dict:
        status = str(args.get("status") or "happened").strip().lower()
        if status not in STATUSES:
            return {"text": "I can mark an event expected, happened, or skipped."}
        note = args.get("note")
        cleaned_note = " ".join(str(note).split()) if note else None
        event_id = args.get("id")
        row = ctx.db.calendar_by_id(int(event_id)) if event_id else None
        if row is None:
            title = " ".join(str(args.get("title") or "").split()).lower()
            if not title:
                return {"text": "Which calendar event should I update?"}
            rows = [
                item
                for item in ctx.db.calendar_between("0001-01-01", "9999-12-31")
                if title in item["title"].lower()
            ]
            if not rows:
                return {"text": f"I don't have {title} on the calendar."}
            if len(rows) > 1:
                choices = ", ".join(f"{item['id']} {item['day']} {item['title']}" for item in rows[:4])
                return {"text": f"Which one: {choices}?"}
            row = rows[0]
        ctx.db.update_calendar(row["id"], status, cleaned_note)
        record(ctx.db, "learned", f"Calendar {row['title']} on {row['day']} is {status}.")
        return {"text": f"I marked {row['title']} on {row['day']} as {status}."}

    registry.add(
        Tool(
            name="add_calendar_event",
            description="Write one event on the calendar. day is today, tomorrow, yesterday, or YYYY-MM-DD.",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "day": {"type": "string"},
                    "time_local": {"type": "string"},
                    "note": {"type": "string"},
                },
                "required": ["title"],
            },
            fn=add_event,
        )
    )
    registry.add(
        Tool(
            name="mark_calendar_event",
            description="Mark a calendar event expected, happened, or skipped.",
            parameters={
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "title": {"type": "string"},
                    "status": {"type": "string"},
                    "note": {"type": "string"},
                },
                "required": ["status"],
            },
            fn=mark_event,
        )
    )
