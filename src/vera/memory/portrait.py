from __future__ import annotations

import re

from vera.memory.journal import record
from vera.memory.retrieve import index_text

_NAME = re.compile(
    r"^(?:my name is|my name's|call me|i am called|i'm called)\s+([a-z][a-z'’-]{1,40}(?:\s+[a-z][a-z'’-]{1,40})?)\s*\.?$",
    re.I,
)
_NOT_A_NAME = {
    "hungry",
    "tired",
    "here",
    "back",
    "done",
    "ready",
    "good",
    "fine",
    "okay",
    "ok",
    "going",
    "not",
    "just",
    "sorry",
    "later",
    "when",
    "after",
    "before",
    "tomorrow",
    "please",
    "late",
    "busy",
    "home",
    "awake",
    "asleep",
    "sick",
    "vera",
}
_WAKE = re.compile(
    r"^(?:i )?(?:usually |normally )?(?:wake(?: up)?|get up) (?:at |around )?(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\s*\.?$",
    re.I,
)
_BED = re.compile(
    r"^(?:i )?(?:usually |normally )?(?:go to (?:bed|sleep)|fall asleep) (?:at |around )?(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\s*\.?$",
    re.I,
)
_MEAL = re.compile(
    r"^(?:i )?(?:usually |normally )?(?:eat |have )?(breakfast|lunch|dinner) (?:at |around )?(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\s*\.?$",
    re.I,
)
_WORK = re.compile(
    r"^(?:i )?(?:usually |normally )?(?:work|start work) (?:from |at )?(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)(?: (?:to|until|till) (\d{1,2}(?::\d{2})?\s*(?:am|pm)?))?\s*\.?$",
    re.I,
)


_NAME_IN = re.compile(
    r"\b(?:my name is|my name's|call me|i am called|i'm called)\s+([a-z][a-z'’-]{1,40})",
    re.I,
)
_WAKE_IN = re.compile(
    r"\b(?:i )?(?:usually |normally )?(?:wake(?: up)?|get up) (?:at |around )?(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)",
    re.I,
)
_BED_IN = re.compile(
    r"\b(?:i )?(?:usually |normally )?(?:go to (?:bed|sleep)|fall asleep) (?:at |around )?(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)",
    re.I,
)
_MEAL_IN = re.compile(
    r"\b(?:i )?(?:usually |normally )?(?:eat |have )?(breakfast|lunch|dinner) (?:at |around )?(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)",
    re.I,
)
_WORK_IN = re.compile(
    r"\b(?:i )?(?:usually |normally )?(?:work|start work) (?:from |at )?(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)(?: (?:to|until|till) (\d{1,2}(?::\d{2})?\s*(?:am|pm)?))?",
    re.I,
)


def absorb(db, embedder, text: str) -> str | None:
    """Learn a name or a daily rhythm. Reply only when that was the whole sentence."""
    cleaned = " ".join(text.split())
    _notice(db, embedder, cleaned)
    return _learn(db, embedder, cleaned)


def known_as(db) -> str:
    rows = db.query(
        "SELECT text FROM facts WHERE text LIKE ? ORDER BY id DESC LIMIT 1",
        ("The user's name is %",),
    )
    if not rows:
        return ""
    return rows[0]["text"].split(" is ", 1)[-1].rstrip(".")


def about_person(db) -> str:
    rows = db.query("SELECT text FROM facts WHERE pinned = 1 ORDER BY id")
    if not rows:
        return "I don't know your name or how your day usually goes yet. Tell me what to call you."
    lines = [row["text"].rstrip(".") for row in rows]
    return "Here's what I've kept. " + ". ".join(lines) + "."


def happened_today(db, moment=None) -> str:
    from datetime import datetime

    moment = moment or datetime.now().astimezone()
    start, end = db.today_bounds(moment)
    rows = db.query(
        "SELECT kind, text, created_at FROM journal WHERE created_at >= ? AND created_at < ? ORDER BY id DESC LIMIT 12",
        (start, end),
    )
    if not rows:
        return "Nothing has been written in the log yet today."
    parts = [f"{_clock(row['created_at'])} {row['text']}" for row in reversed(rows)]
    return "Today, newest last. " + "; ".join(parts) + "."


def _notice(db, embedder, text: str) -> None:
    name = _NAME_IN.search(text)
    if name:
        called = _title(name.group(1))
        if called.lower() not in _NOT_A_NAME:
            _keep(db, embedder, "The user's name is ", f"The user's name is {called}.")
    wake = _WAKE_IN.search(text)
    if wake:
        _keep(db, embedder, "The user wakes up at ", f"The user wakes up at {_clock_phrase(wake.group(1))}.")
    bed = _BED_IN.search(text)
    if bed:
        _keep(db, embedder, "The user goes to bed at ", f"The user goes to bed at {_clock_phrase(bed.group(1))}.")
    meal = _MEAL_IN.search(text)
    if meal:
        which = meal.group(1).lower()
        _keep(db, embedder, f"The user eats {which} at ", f"The user eats {which} at {_clock_phrase(meal.group(2))}.")
    work = _WORK_IN.search(text)
    if work:
        start = _clock_phrase(work.group(1))
        finish = _clock_phrase(work.group(2)) if work.group(2) else ""
        phrase = f"from {start} to {finish}" if finish else f"at {start}"
        _keep(db, embedder, "The user works ", f"The user works {phrase}.")


def _learn(db, embedder, text: str) -> str | None:
    name = _NAME.match(text)
    if name:
        called = _title(name.group(1))
        if called.lower() in _NOT_A_NAME:
            return None
        _keep(db, embedder, "The user's name is ", f"The user's name is {called}.")
        return f"I'll call you {called}."
    wake = _WAKE.match(text)
    if wake:
        when = _clock_phrase(wake.group(1))
        _keep(db, embedder, "The user wakes up at ", f"The user wakes up at {when}.")
        return f"I'll remember that you wake up at {when}."
    bed = _BED.match(text)
    if bed:
        when = _clock_phrase(bed.group(1))
        _keep(db, embedder, "The user goes to bed at ", f"The user goes to bed at {when}.")
        return f"I'll remember that you go to bed at {when}."
    meal = _MEAL.match(text)
    if meal:
        which = meal.group(1).lower()
        when = _clock_phrase(meal.group(2))
        _keep(db, embedder, f"The user eats {which} at ", f"The user eats {which} at {when}.")
        return f"I'll remember that {which} is at {when}."
    work = _WORK.match(text)
    if work:
        start = _clock_phrase(work.group(1))
        finish = _clock_phrase(work.group(2)) if work.group(2) else ""
        phrase = f"from {start} to {finish}" if finish else f"at {start}"
        _keep(db, embedder, "The user works ", f"The user works {phrase}.")
        return f"I'll remember that you work {phrase}."
    return None


def _keep(db, embedder, prefix: str, text: str) -> None:
    row_id = db.replace_prefixed_fact(prefix, text)
    index_text(db, embedder, "fact", row_id, text)
    record(db, "learned", text)


def _title(name: str) -> str:
    return " ".join(part[:1].upper() + part[1:] for part in name.split())


def _clock_phrase(value: str) -> str:
    return " ".join(value.split())


def _clock(stamp: str) -> str:
    if "T" in stamp:
        return stamp.split("T", 1)[1][:5]
    return stamp[:5]
