from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass
class ParsedItem:
    name: str
    grams: float | None = None
    pieces: float | None = None


def parse_meal_utterance(text: str) -> tuple[str | None, list[ParsedItem]] | None:
    lowered = text.lower()
    if not re.search(r"\b(log|ate|eaten|having|had|breakfast|lunch|dinner|snack)\b", lowered):
        return None
    items: list[ParsedItem] = []
    for match in re.finditer(
        r"(\d+(?:\.\d+)?)\s*(eggs|egg|bananas|banana|apples|apple|oranges|orange|slices|slice|scoops|scoop)\b",
        lowered,
    ):
        name = match.group(2)
        if name.endswith("s") and name not in {"oats"}:
            name = name[:-1]
        items.append(ParsedItem(name=name, pieces=float(match.group(1))))
    for match in re.finditer(
        r"(\d+(?:\.\d+)?)\s*(?:grams|gram|g)\b(?:\s+of)?\s+([a-z][a-z ]{0,40})",
        lowered,
    ):
        name = re.split(r"\b(for|and|with|log|please)\b", match.group(2), maxsplit=1)[0].strip()
        if name:
            items.append(ParsedItem(name=name, grams=float(match.group(1))))
    if not items:
        return None
    meal = None
    for label in ("breakfast", "lunch", "dinner", "snack"):
        if label in lowered:
            meal = label
            break
    return meal, items


def parse_weight(text: str) -> float | None:
    match = re.search(
        r"(\d+(?:\.\d+)?)\s*(kg|kilos|kilograms|lb|lbs|pounds)?",
        text.lower(),
    )
    if not match:
        return None
    value = float(match.group(1))
    unit = match.group(2) or ""
    if unit in {"lb", "lbs", "pounds"}:
        value *= 0.45359237
    elif unit == "" and not re.search(r"\b(weigh|weight|kg|kilo)\b", text.lower()):
        return None
    if not 25 <= value <= 350:
        return None
    return round(value, 2)


def parse_clock(text: str) -> str | None:
    match = re.search(r"\bat\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", text.lower())
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    ampm = match.group(3) or ""
    if ampm == "pm" and hour < 12:
        hour += 12
    if ampm == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


def parse_new_check(text: str) -> dict | None:
    lowered = text.lower()
    if not re.search(r"\b(every|each)\b", lowered):
        return None
    if not re.search(r"\b(ask|remind|check|tell)\b", lowered):
        return None
    interval = re.search(r"\bevery\s+(\d+)\s*(minute|minutes|hour|hours)\b", lowered)
    if interval:
        amount = int(interval.group(1))
        minutes = amount * 60 if "hour" in interval.group(2) else amount
        return {
            "name": "interval check",
            "prompt": text.strip(),
            "cadence": "interval",
            "time_local": None,
            "interval_minutes": minutes,
            "expects": "weight" if re.search(r"\b(weigh|weight)\b", lowered) else None,
        }
    if re.search(r"evening|tonight|night", lowered):
        clock = "20:00"
    elif re.search(r"afternoon", lowered):
        clock = "14:00"
    elif re.search(r"noon", lowered):
        clock = "12:00"
    else:
        clock = "08:00"
    explicit = parse_clock(text)
    if explicit:
        clock = explicit
    expects = "weight" if re.search(r"\b(weigh|weight)\b", lowered) else None
    cadence = "weekdays" if re.search(r"weekday", lowered) else "daily"
    if expects == "weight":
        name = "weight"
        prompt = "What is your weight?"
    else:
        name = "check"
        prompt = text.strip().rstrip(".")
        prompt = re.sub(r"^(hey vera[, ]*)", "", prompt, flags=re.I).strip()
        if not prompt.lower().endswith("?"):
            prompt = prompt[:1].upper() + prompt[1:]
    return {
        "name": name,
        "prompt": prompt,
        "cadence": cadence,
        "time_local": clock,
        "interval_minutes": None,
        "expects": expects,
    }


def parse_remove_check(text: str) -> str | None:
    match = re.search(
        r"\b(?:stop|remove|cancel|drop)\b(?:\s+the)?\s+(.+?)\s+check\b",
        text.lower(),
    )
    if not match:
        return None
    name = match.group(1).strip()
    name = re.sub(r"^(the|my|that)\s+", "", name).strip()
    return name or None


def due_in_minutes(minutes: int, moment: datetime | None = None) -> str:
    moment = moment or datetime.now().astimezone()
    return (moment + timedelta(minutes=minutes)).isoformat(timespec="seconds")
