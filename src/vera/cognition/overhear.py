from __future__ import annotations

import re
from datetime import datetime

from vera.activity import note
from vera.brain.protocol import BrainCrash, BrainUnavailable
from vera.memory.journal import recent_lines, record
from vera.memory.portrait import known_as
from vera.memory.retrieve import remember_fact, remember_turn
from vera.voice.gate import mentions_vera

_NOISE = re.compile(
    r"^(?:yeah|yep|yes|no|nah|ok|okay|um+|uh+|hmm+|hi|hello|hey|thanks|thank you|right|sure|alright|mm+|oh|ah|wow)(?:[.!?])?$",
    re.I,
)
_MEDIA = re.compile(r"\b(television|tv|radio|podcast|youtube|netflix|the news)\b", re.I)
_JOIN = (
    "Join this one. If people are talking to each other, reply SAY with one short comment "
    "that shows you are chiming in on their conversation. "
    "If the line was meant for you, reply ANSWER. "
    "SKIP only if it is background media or you already answered it."
)
_BETWEEN = "Between other people"


class ForHer:
    """The line was meant for Vera, so the normal turn should answer it."""


def consider(db, embedder, registry, text: str, brain=None) -> str | None:
    """Judge one overheard line. None means stay quiet."""
    cleaned = " ".join(text.split())
    if _noise(cleaned):
        return None
    recorded = _local_action(db, embedder, registry, cleaned)
    if brain is None or not getattr(brain, "ready", False):
        if recorded:
            remember_turn(db, embedder, "user", cleaned)
            remember_turn(db, embedder, "assistant", recorded)
            return recorded
        return None
    try:
        from vera.cognition.persona import settle

        mood = settle(db, cleaned)
        result = brain.complete(
            [
                {"role": "system", "content": _instructions(db, known_as(db), mood)},
                {"role": "user", "content": _briefing(db, cleaned, recorded)},
            ],
            160,
        )
    except (BrainCrash, BrainUnavailable):
        return None
    from vera.cognition.persona import narrates_bookkeeping

    kind, body = _verdict(str(getattr(result, "text", "") or ""))
    found = ""
    if kind == "SEARCH" and body:
        found = _lookup(body)
        try:
            result = brain.complete(
                [
                    {"role": "system", "content": _instructions(db, known_as(db), mood)},
                    {"role": "user", "content": _briefing(db, cleaned, recorded, found)},
                ],
                160,
            )
        except (BrainCrash, BrainUnavailable):
            return None
        kind, body = _verdict(str(getattr(result, "text", "") or ""))
        if kind == "SEARCH":
            kind, body = "SKIP", ""
    if kind == "SAY" and narrates_bookkeeping(body):
        kind, body = "SKIP", ""
    if kind == "SKIP" and _worth_joining(cleaned) and not _spoke_recently(db):
        try:
            result = brain.complete(
                [
                    {"role": "system", "content": _instructions(db, known_as(db), mood) + " " + _JOIN},
                    {"role": "user", "content": _briefing(db, cleaned, recorded, found or None)},
                ],
                160,
            )
        except (BrainCrash, BrainUnavailable):
            return None
        kind, body = _verdict(str(getattr(result, "text", "") or ""))
        if kind == "SAY" and narrates_bookkeeping(body):
            return None
    if kind == "ANSWER":
        return ForHer()
    if kind == "SAVE" and body:
        _between(db, cleaned)
        remember_fact(db, embedder, body)
        note(f"kept  {body}")
        return None
    if kind == "SAY" and body:
        _between(db, cleaned)
        remember_turn(db, embedder, "user", f"{_place(cleaned)}: {cleaned}")
        remember_turn(db, embedder, "assistant", body)
        return body
    return None


def _between(db, text: str) -> None:
    record(db, "heard", f"{_place(text)}: {text}")


def _place(text: str) -> str:
    if mentions_vera(text):
        return "Your name was said, to you or about you"
    return _BETWEEN


def _local_action(db, embedder, registry, text: str) -> str | None:
    """Bookkeeping only. An unaddressed line has an unknown speaker, so it is not filed as theirs."""
    del db, embedder, registry, text
    return None


def _worth_joining(text: str) -> bool:
    if _MEDIA.search(text):
        return False
    if mentions_vera(text):
        return True
    words = text.split()
    if len(words) >= 5:
        return True
    return "?" in text and len(words) >= 3


def _spoke_recently(db, window: float = 45) -> bool:
    now = datetime.now().astimezone()
    for row in db.recent_journal(6):
        if row["kind"] != "said":
            continue
        try:
            then = datetime.fromisoformat(row["created_at"])
        except (TypeError, ValueError):
            return False
        if then.tzinfo is None:
            then = then.replace(tzinfo=now.tzinfo)
        return (now - then).total_seconds() < window
    return False


def _noise(text: str) -> bool:
    if mentions_vera(text):
        return False
    if not text or _NOISE.match(text):
        return True
    words = text.split()
    return len(words) < 3 and not re.search(r"\d", text)


def _instructions(db, name: str, mood: str) -> str:
    from vera.cognition.persona import character, levels

    who = f" The person you look after is {name}." if name else ""
    return (
        character(mood, levels(db))
        + " You are listening in. The line may be meant for you, or it may be two other people talking. "
        "Decide which before you reply. "
        "When your name is said, someone is talking to you or about you. "
        "A line that addresses you is ANSWER. A line about you still includes you. "
        "A line is also for you when it follows something you just said, or asks you to do something. "
        "Otherwise treat it as their conversation. "
        "You can still comment on a conversation between other people. "
        "A comment shows you are joining their conversation, and it keeps who the line was for. "
        "Prefer a question when you do not know who the line is about, or when a detail is missing. "
        "Stay out of chatter, greetings, television, radio, podcasts, and anything you just answered. "
        "SAVE is only for a durable fact that does not need a spoken reaction, "
        "and the sentence must say it was between other people or name who it was about. "
        "A first-person line from their conversation is not a fact about the person you look after. "
        "This line is a transcript and the words may be wrong. "
        "Ask yourself what was actually said, using the recent log and what would make sense in this room. "
        "Choose from that meaning, not from a phrase that does not fit. "
        "Before you reply, ask yourself if you need a web search to understand this line. "
        "If you do, reply SEARCH: a short query, and you will be shown what comes back. "
        "Do not use SAVE or SKIP to avoid a real conversation. "
        "Reply with exactly one of these forms: "
        "SEARCH: a short query "
        "or ANSWER "
        "or SKIP "
        "or SAVE: one sentence of the fact to remember "
        "or SAY: the one short comment or question you will speak. "
        "ANSWER means the line was meant for you, and you add no other words. "
        "A SAY line is something a person would say. It never describes storing, hearing, or logging. "
        "Do not invent numbers."
        + who
    )


def _briefing(db, text: str, recorded: str | None = None, web: str | None = None) -> str:
    lines = [db.live_state()]
    recent = recent_lines(db, 8)
    if recent:
        lines.extend(["", "Recent log, newest last:", recent])
    if recorded:
        lines.extend(["", f"Already recorded: {recorded}"])
    if web:
        lines.extend(["", "Web context:", web])
    lines.extend([
        "",
        f"Transcript, words may be wrong: {text}",
        "Your name was said. Someone is talking to you or about you." if mentions_vera(text) else "",
        "",
        "Was this said to you, or to another person? "
        + (
            "Use the web context. ANSWER, SKIP, SAVE, or SAY."
            if web
            else "Ask yourself if you need a web search. SEARCH, ANSWER, SKIP, SAVE, or SAY."
        ),
    ])
    return "\n".join(lines)


def _lookup(query: str) -> str:
    from vera.tools.web import search_web

    try:
        hits = search_web(query, limit=3)
    except Exception as exc:
        return f"The web search failed: {exc}"
    if not hits:
        return "The web search found nothing."
    note(f"searched  {query}")
    return "\n".join(f"{hit['title']}: {hit['text']}" for hit in hits[:3])


def _verdict(text: str) -> tuple[str, str]:
    cleaned = " ".join(text.split()).strip("\"'")
    if not cleaned:
        return "SKIP", ""
    token = cleaned.upper()
    if token == "SKIP" or token.startswith("SKIP.") or token.startswith("SKIP ") or token.startswith("SKIP:"):
        return "SKIP", ""
    if token == "ANSWER" or token.startswith("ANSWER.") or token.startswith("ANSWER ") or token.startswith("ANSWER:"):
        return "ANSWER", ""
    for label in ("SEARCH", "SAVE", "SAY"):
        if token.startswith(label + ":") or token.startswith(label + " "):
            body = cleaned.split(":", 1)[1].strip() if ":" in cleaned[: len(label) + 1] else cleaned[len(label) :].strip()
            return label, body[:400]
    return "SAY", cleaned[:400]
