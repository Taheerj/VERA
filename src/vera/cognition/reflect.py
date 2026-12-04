from __future__ import annotations

from vera.brain.protocol import BrainCrash, BrainUnavailable
from vera.memory.journal import recall, recent_lines
from vera.memory.portrait import known_as


def decide(db, embedder, brain, check) -> str | None:
    """Ask what to say for a scheduled prompt. None means speak the saved prompt."""
    if brain is None or not getattr(brain, "ready", False):
        return None
    try:
        result = brain.complete([
            {"role": "system", "content": _instructions(db, known_as(db))},
            {"role": "user", "content": _briefing(db, embedder, check)},
        ], 180)
    except (BrainCrash, BrainUnavailable):
        return None
    text = " ".join(str(result.text or "").split())
    if not text:
        return None
    if _skip(text):
        return "SKIP"
    return text[:400]


def _instructions(db, name: str) -> str:
    from vera.cognition.persona import character, levels

    who = (
        f" The person you look after is {name}. Other people may be in the room, "
        "so a recent line may have been someone else."
        if name
        else " Other people may be in the room, so a recent line may have been someone else."
    )
    mood = db.meta("mood") or "steady"
    return (
        character(mood, levels(db))
        + " You are deciding what to say for one scheduled prompt. "
        "You know the local day and time, and the calendar in the database. "
        "Look at what should be happening now, or should already have happened by this clock. "
        "If the log or the calendar tells you how it went, comment on that. "
        "If it should have happened and you do not know, ask one short question. "
        "Use the log. Prefer what happened most recently over older notes. "
        "If the prompt is already handled and the calendar needs nothing from you, "
        "or you said the same thing in the last few hours, reply with exactly SKIP. "
        "Otherwise reply with only the words you will speak, in one or two short sentences. "
        "Do not invent a calendar event or a number."
        + who
    )


def _briefing(db, embedder, check) -> str:
    prompt = str(check["prompt"])
    lines = [
        f"Scheduled check: {check['name']}.",
        f"Saved prompt: {prompt}",
        "",
        db.live_state(),
    ]
    recent = recent_lines(db, 8)
    if recent:
        lines.extend(["", "Recent log, newest last:", recent])
    related = recall(db, embedder, prompt, k=6)
    if related:
        lines.append("")
        lines.append("Related memory, newer matches ranked higher:")
        lines.extend(f"- {item['text']}" for item in related)
    lines.extend([
        "",
        "What should you say or do? Comment, ask, or reply SKIP if nothing needs saying.",
    ])
    return "\n".join(lines)


def _skip(text: str) -> bool:
    token = text.strip().strip("\"'").upper()
    return token == "SKIP" or token.startswith("SKIP.") or token.startswith("SKIP ")
