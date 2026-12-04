from __future__ import annotations

from vera.tools.registry import Registry, Tool


def _match_checks(rows, name: str):
    key = name.lower().strip()
    exact = [row for row in rows if row["name"].lower() == key]
    if exact:
        return exact
    return [row for row in rows if key and key in row["name"].lower()]


def register(registry: Registry) -> None:
    ctx = registry.ctx

    def add_check(args: dict) -> dict:
        name = str(args.get("name") or "check").strip()
        prompt = str(args.get("prompt") or name).strip()
        cadence = str(args.get("cadence") or "daily")
        if cadence not in {"daily", "weekdays", "interval"}:
            return {"text": "A check can be daily, weekdays, or an interval."}
        time_local = args.get("time_local")
        interval = args.get("interval_minutes")
        if cadence == "interval" and not interval:
            return {"text": "An interval check needs a number of minutes."}
        if cadence != "interval" and not time_local:
            time_local = "08:00"
        expects = args.get("expects")
        tool_name = args.get("tool_name")
        check_id = ctx.db.add_check(name, prompt, cadence, time_local, interval, expects, tool_name)
        when = time_local if cadence != "interval" else f"every {interval} minutes"
        return {
            "text": f"I'll do the {name} check {cadence} at {when}. Say remove the {name} check if you want that to stop.",
            "check_id": check_id,
        }

    def remove_check(args: dict) -> dict:
        name = str(args.get("name") or "").strip()
        rows = _match_checks(ctx.db.active_checks(), name)
        if not rows:
            return {"text": f"I don't have an active check matching {name or 'that'}."}
        if len(rows) > 1 and not args.get("confirm"):
            names = ", ".join(row["name"] for row in rows)
            return {"text": f"Which check should I stop: {names}?"}
        for row in rows if args.get("confirm") or len(rows) == 1 else rows[:1]:
            ctx.db.remove_check(row["id"])
        if len(rows) == 1:
            return {"text": f"I stopped the {rows[0]['name']} check. The record stays in the database."}
        return {"text": "I stopped those checks. The records stay in the database."}

    def list_checks(args: dict) -> dict:
        rows = ctx.db.active_checks()
        if not rows:
            return {"text": "You have no active checks."}
        lines = []
        for row in rows:
            when = row["time_local"] or f"every {row['interval_minutes']} minutes"
            lines.append(f"{row['name']}, {row['cadence']} at {when}: {row['prompt']}")
        return {"text": "I'm checking: " + "; ".join(lines)}

    def drop_tool(args: dict) -> dict:
        name = str(args.get("name") or "").strip()
        if not name:
            return {"text": "Which tool should I drop?"}
        ctx.db.disable_plugin(name)
        registry.tools.pop(name, None)
        return {"text": f"I disabled {name}. I'll skip it the next time I start."}

    registry.add(
        Tool(
            name="add_check",
            description="Save a recurring check. cadence is daily, weekdays, or interval.",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "prompt": {"type": "string"},
                    "cadence": {"type": "string"},
                    "time_local": {"type": "string"},
                    "interval_minutes": {"type": "integer"},
                    "expects": {"type": "string"},
                    "tool_name": {"type": "string"},
                },
                "required": ["name", "prompt", "cadence"],
            },
            fn=add_check,
        )
    )
    registry.add(
        Tool(
            name="remove_check",
            description="Stop an active check by name. The row stays in the database.",
            parameters={"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
            fn=remove_check,
        )
    )
    registry.add(
        Tool(
            name="list_checks",
            description="List active checks.",
            parameters={"type": "object", "properties": {}},
            fn=list_checks,
        )
    )
    registry.add(
        Tool(
            name="drop_tool",
            description="Disable a tool she wrote. The file stays on disk.",
            parameters={"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
            fn=drop_tool,
        )
    )
