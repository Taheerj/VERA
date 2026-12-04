from __future__ import annotations

import re
from datetime import datetime, timedelta

from vera.brain.loop import answer_with_retry
from vera.context.assemble import Counter, compact
from vera.memory.portrait import about_person, absorb, happened_today
from vera.memory.retrieve import remember_turn
from vera.tools.meals import log_items
from vera.tools.parse import parse_meal_utterance, parse_new_check, parse_remove_check, parse_weight
from vera.tools.registry import Registry


def _say(db, embedder, text: str) -> str:
    remember_turn(db, embedder, "assistant", text)
    return text


def handle_utterance(
    db,
    embedder,
    registry: Registry,
    text: str,
    brain=None,
    config=None,
    counter: Counter | None = None,
    heard: bool = False,
) -> str:
    cleaned = text.strip()
    if not cleaned:
        return "I didn't catch that."
    shown = f"Transcript: {cleaned}" if heard else cleaned
    remember_turn(db, embedder, "user", shown)
    learned = None if heard else absorb(db, embedder, cleaned)
    counter = counter or Counter()
    if config is not None:
        compact(db, counter, config.input_budget)
    if _model_ready(brain, config):
        spoken = answer_with_retry(brain, registry, db, embedder, counter, config, shown, heard)
        if spoken.startswith("I'm restarting to load the new tool."):
            return spoken
        return spoken
    if learned:
        return _say(db, embedder, learned)
    if heard:
        return _say(db, embedder, "I didn't catch that clearly. Say it once more.")
    fast = _fast_path(db, embedder, registry, cleaned)
    if fast is not None:
        return _say(db, embedder, fast)
    return _say(db, embedder, "The model isn't in yet. Ask me again in a moment and I'll answer properly.")


def _model_ready(brain, config) -> bool:
    if brain is None or config is None:
        return False
    return bool(getattr(brain, "ready", True))


def _fast_path(db, embedder, registry: Registry, text: str) -> str | None:
    lowered = text.lower()
    removal = parse_remove_check(text)
    if removal:
        return registry.call("remove_check", {"name": removal})["text"]
    if re.search(r"what do you know about me|who am i|what(?:'s| is) my name", lowered):
        return about_person(db)
    if re.search(r"what happened today|what have you been doing|what(?:'s| has) been going on", lowered):
        return happened_today(db)
    if re.search(r"what are you checking|list (your|the|my) checks", lowered):
        return registry.call("list_checks", {})["text"]
    if re.search(r"what did i eat", lowered):
        return _meals_report(db, yesterday="yesterday" in lowered)
    waiting = db.awaiting_check()
    if waiting and waiting["expects"] == "weight":
        weight = parse_weight(text if re.search(r"\d", text) else text)
        if weight is None and re.search(r"\d", text):
            weight = parse_weight(text + " kg")
        if weight is not None:
            return registry.call("log_weight", {"kg": weight})["text"]
    if re.search(r"\b(weigh|weight)\b", lowered) and re.search(r"\d", text):
        weight = parse_weight(text)
        if weight is not None:
            return registry.call("log_weight", {"kg": weight})["text"]
    meal = parse_meal_utterance(text)
    if meal:
        label, items = meal
        return log_items(registry.ctx, label, items)["text"]
    created = parse_new_check(text)
    if created and not re.search(r"\b(add up|total|calories|code|tool)\b", lowered):
        return registry.call("add_check", created)["text"]
    return None


def _meals_report(db, yesterday: bool) -> str:
    moment = datetime.now().astimezone()
    if yesterday:
        moment = moment - timedelta(days=1)
    start, end = db.today_bounds(moment)
    meals = db.meals_between(start, end)
    when = "yesterday" if yesterday else "today"
    if not meals:
        return f"I don't have any meals logged for {when}."
    total = round(sum(meal["kcal"] for meal in meals))
    parts = []
    for meal in meals:
        names = ", ".join(item["name"] for item in meal["items"])
        label = meal["meal"] or "meal"
        parts.append(f"{label}: {names}, {meal['kcal']} calories")
    return f"For {when}, {total} calories. " + "; ".join(parts) + "."
