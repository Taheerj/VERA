from __future__ import annotations

from datetime import datetime, timedelta

from vera.memory.retrieve import remember_fact as save_fact
from vera.tools.parse import due_in_minutes, parse_weight
from vera.tools.registry import Registry, Tool


def register(registry: Registry) -> None:
    ctx = registry.ctx

    def log_weight(args: dict) -> dict:
        kg = args.get("kg")
        if args.get("pounds") is not None:
            kg = float(args["pounds"]) * 0.45359237
        if kg is None and args.get("text"):
            kg = parse_weight(str(args["text"]))
        if kg is None:
            return {"text": "Tell me the weight in kilograms."}
        value = round(float(kg), 2)
        ctx.db.log_weight(value, args.get("note"))
        waiting = ctx.db.awaiting_check()
        if waiting and waiting["expects"] == "weight":
            ctx.db.answer_check(waiting["id"], f"{value} kg")
        return {"text": f"Logged {value} kilograms."}

    def set_reminder(args: dict) -> dict:
        text = str(args.get("text", "")).strip()
        if not text:
            return {"text": "What should I remind you about?"}
        if args.get("due_at"):
            due = str(args["due_at"])
        elif args.get("in_minutes") is not None:
            due = due_in_minutes(int(args["in_minutes"]))
        else:
            due = (datetime.now().astimezone() + timedelta(hours=1)).isoformat(timespec="seconds")
        ctx.db.add_reminder(text, due)
        return {"text": f"I'll remind you at {due}: {text}"}

    def remember(args: dict) -> dict:
        text = str(args.get("text", "")).strip()
        if not text:
            return {"text": "What should I remember?"}
        save_fact(ctx.db, ctx.embedder, text, pinned=1 if args.get("pinned") else 0)
        return {"text": "I'll remember that."}

    registry.add(
        Tool(
            name="log_weight",
            description="Save a body weight in kilograms.",
            parameters={
                "type": "object",
                "properties": {"kg": {"type": "number"}, "pounds": {"type": "number"}, "text": {"type": "string"}},
            },
            fn=log_weight,
        )
    )
    registry.add(
        Tool(
            name="set_reminder",
            description="Save a one-time reminder.",
            parameters={
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "due_at": {"type": "string"},
                    "in_minutes": {"type": "integer"},
                },
                "required": ["text"],
            },
            fn=set_reminder,
        )
    )
    registry.add(
        Tool(
            name="remember_fact",
            description="Save an exact fact that must survive context compaction.",
            parameters={"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
            fn=remember,
        )
    )
