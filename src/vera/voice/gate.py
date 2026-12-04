from __future__ import annotations

import re


def route_transcript(text: str, wake_phrase: str = "hey vera", forced: bool = False) -> tuple[str, str]:
    """Addressed speech is a request. Everything else is still worth judging."""
    cleaned = " ".join(text.split())
    if not cleaned:
        return "drop", ""
    if forced:
        return "address", cleaned
    command = accepted_command(cleaned, wake_phrase)
    if command is not None:
        return "address", command or cleaned
    return "overhear", cleaned


def accepted_command(text: str, wake_phrase: str = "hey vera") -> str | None:
    cleaned = re.sub(r"[^a-z0-9 ]", " ", text.lower())
    cleaned = " ".join(cleaned.split())
    for prefix in (wake_phrase, "ok vera", "hey vera", "hi vera", "hello vera", "vera"):
        prefix = " ".join(prefix.split())
        if cleaned == prefix or cleaned.startswith(prefix + " "):
            return cleaned[len(prefix) :].strip()
    return None


def mentions_vera(text: str) -> bool:
    return bool(re.search(r"\bvera\b", text.lower()))
