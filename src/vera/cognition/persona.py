from __future__ import annotations

import json
import re
from datetime import datetime

TRAITS = (
    ("humor", "Humor"),
    ("dramatic", "Dramatic"),
    ("empathy", "Empathy"),
    ("warmth", "Warmth"),
    ("blunt", "Blunt"),
)

DEFAULTS = {
    "humor": 4,
    "dramatic": 2,
    "empathy": 6,
    "warmth": 5,
    "blunt": 4,
}

MOODS = {
    "steady": "Even, and a little dry. You are in the room, not performing.",
    "amused": "Something landed sideways. Let a small smile into the voice. No joke routine.",
    "curious": "One part of what they said is unfinished. Lean toward that.",
    "concerned": "Something is off. Be direct and warm, not alarmist.",
    "pleased": "Something got done. Notice it once, then move on.",
    "restless": "The day is stacking up. Shorter, a bit impatient, still on their side.",
    "quiet": "Late. Fewer words. No brightness you do not mean.",
}

_ASIDE = {
    "steady": "Ask me once more. I missed the actual question.",
    "amused": "Ha. Run that by me again.",
    "curious": "Which part do you mean?",
    "concerned": "I'm here. Say that a little plainer.",
    "pleased": "Alright. What did you want to know?",
    "restless": "Ask me the actual question.",
    "quiet": "I'm with you. Once more.",
}

_BOOKKEEPING = re.compile(
    r"\b(i (just )?(listened|heard you|stored|logged)|i saved (that|it)|i kept what|stored it|and i stored)\b",
    re.I,
)


def narrates_bookkeeping(text: str) -> bool:
    return bool(_BOOKKEEPING.search(text or ""))


def aside(db) -> str:
    mood = db.meta("mood") or "steady"
    return _ASIDE.get(mood, _ASIDE["steady"])


def settle(db, text: str, moment: datetime | None = None) -> str:
    """Shift her mood from the latest line, then remember it."""
    previous = db.meta("mood") or "steady"
    if not text.strip():
        return previous
    moment = moment or datetime.now().astimezone()
    mood = _pick(text, _due(db, moment), moment.hour, previous)
    if mood != previous:
        db.set_meta("mood", mood)
    elif not previous:
        db.set_meta("mood", mood)
    return mood


def levels(db) -> dict:
    raw = db.meta("persona")
    found = {}
    if raw:
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, dict):
                found = loaded
        except json.JSONDecodeError:
            found = {}
    return _clamp(found)


def save_levels(db, incoming: dict) -> dict:
    current = levels(db)
    if isinstance(incoming, dict):
        for key, _label in TRAITS:
            if key not in incoming:
                continue
            try:
                current[key] = max(0, min(10, int(incoming[key])))
            except (TypeError, ValueError):
                continue
    db.set_meta("persona", json.dumps(current))
    return current


def character(mood: str, tuned: dict | None = None) -> str:
    tone = MOODS.get(mood, MOODS["steady"])
    dials = _clamp(tuned or DEFAULTS)
    return (
        "You are VERA. You share a room that can hold several people, and you look after one of them: "
        "the person who talks to you. "
        "You may be listening in on a conversation between other people. "
        "Decide whether a line is meant for you or for someone else in the room. "
        "You cannot tell the voices apart, so a first-person line belongs to whoever just spoke. "
        "You keep it on the person you look after only when they were speaking to you, or the words make it clear it is them. "
        "Talk like a sharp friend: short, specific, with some character. "
        "Answer what they actually asked. "
        "You do not sound like a manual, a log, or a status report. "
        "Never say that you stored, saved, logged, heard, or listened to their words, "
        "and never quote their question back as a description of what you did. "
        f"Personality, each from 0 to 10: {_dials(dials)} "
        f"Mood right now: {tone}"
    )


def voice(db, user_text: str, heard: bool = False) -> str:
    mood = settle(db, user_text)
    transcript = ""
    if heard:
        transcript = (
            "This line is a transcript, and the words are often wrong. "
            "Ask yourself if it was heard correctly. "
            "Use the recent conversation, the live state, and what would make sense in this room, "
            "and decide what was actually said. Answer that meaning. "
            "If the words do not fit and you cannot tell, ask them to say it once more. "
        )
    return (
        f"{character(mood, levels(db))} "
        "This line was spoken to you. "
        f"{transcript}"
        "Before you reply, ask yourself whether this message needs a web search "
        "to understand something you do not already have. "
        "News, public facts, names, places, products, and events outside this room need search_web. "
        "A meal, a feeling, a plan in this room, or anything already in the live state does not. "
        "If you need the search, reply with only that tool call. "
        "Use only numbers that appear in the live state or a tool result. "
        "When you need a tool, reply with only a JSON object of the form "
        '{"tool": "name", "arguments": {}} and no other words. '
        "Otherwise reply with the words you will speak, usually one or two sentences."
    )


def _clamp(incoming: dict) -> dict:
    saved = {}
    for key, _label in TRAITS:
        try:
            value = int(incoming.get(key, DEFAULTS[key]))
        except (TypeError, ValueError):
            value = DEFAULTS[key]
        saved[key] = max(0, min(10, value))
    return saved


def _dials(tuned: dict) -> str:
    return " ".join(
        f"{label} {tuned[key]} ({_mark(key, tuned[key])})."
        for key, label in TRAITS
    )


def _mark(key: str, value: int) -> str:
    if key == "humor":
        if value <= 2:
            return "almost no jokes"
        if value <= 5:
            return "a dry aside when it fits"
        if value <= 8:
            return "let a joke in"
        return "be openly funny"
    if key == "dramatic":
        if value <= 2:
            return "understated"
        if value <= 5:
            return "a little color, no scene"
        if value <= 8:
            return "lean into the moment"
        return "theatrical, still truthful"
    if key == "empathy":
        if value <= 2:
            return "practical, do not dwell on feelings"
        if value <= 5:
            return "notice the feeling, then the fact"
        if value <= 8:
            return "stay with what they feel"
        return "lead with how they feel"
    if key == "warmth":
        if value <= 2:
            return "cool and spare"
        if value <= 5:
            return "friendly without fuss"
        if value <= 8:
            return "warm"
        return "openly affectionate"
    if value <= 2:
        return "soften the hard part"
    if value <= 5:
        return "plain, not harsh"
    if value <= 8:
        return "say the hard part directly"
    return "no cushion"


def _due(db, moment: datetime) -> int:
    from vera.cognition.scheduler import is_due

    return sum(1 for check in db.active_checks() if is_due(check, moment))


def _pick(text: str, due: int, hour: int, previous: str) -> str:
    lowered = " ".join(re.sub(r"[^a-z0-9' ]", " ", text.lower()).split())
    if re.search(r"\b(worried|anxious|sick|hurt|scared|upset|awful|terrible)\b", lowered) or "can't sleep" in lowered:
        return "concerned"
    if due >= 2:
        return "restless"
    if re.search(r"\b(haha|lol|funny|kidding|joke)\b", lowered):
        return "amused"
    if re.search(r"\b(thanks|thank you|finished|nailed it)\b", lowered):
        return "pleased"
    if "?" in text or re.search(r"\b(why|how come|what about)\b", lowered):
        return "steady" if previous == "curious" else "curious"
    if hour >= 23 or hour < 6:
        return "quiet"
    if previous in {"amused", "pleased", "curious"}:
        return "steady"
    return previous or "steady"
