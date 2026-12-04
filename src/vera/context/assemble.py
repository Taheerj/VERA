from __future__ import annotations

import re
from dataclasses import dataclass

@dataclass
class Counter:
    def count(self, text: str) -> int:
        return max(1, (len(text) + 2) // 3)


def message_tokens(counter: Counter, messages: list[dict]) -> int:
    return sum(counter.count(f"{message['role']}\n{message['content']}") for message in messages)


def assemble(
    db,
    embedder,
    registry,
    user_text: str,
    counter: Counter,
    input_budget: int,
    recent_scale: float = 1.0,
    memory_pressure: bool = False,
    heard: bool = False,
) -> list[dict]:
    from vera.memory.journal import recall, recent_lines

    state = db.live_state()
    pressure = ""
    if memory_pressure:
        pressure = (
            "\nMemory pressure: call remember_fact for any exact detail that must survive. "
            "Do not put meals, weight, or checks into the summary; they already live in the database."
        )
    from vera.cognition.persona import voice

    parts = [f"{voice(db, user_text, heard)}\n\nTools:\n{registry.catalog()}\n\nLive state:\n{state}{pressure}"]
    summary = db.latest_summary()
    if summary:
        parts.append(f"Earlier conversation, summarized:\n{summary}")
    log = recent_lines(db, 6)
    if log:
        parts.append(f"Recent log, newest last:\n{log}")
    if user_text.strip():
        hits = recall(db, embedder, user_text, k=4)
        if hits:
            recalled = "\n".join(f"- {hit['text']}" for hit in hits)
            parts.append(f"Recalled notes, newer first:\n{recalled}")
    messages = [{"role": "system", "content": "\n\n".join(parts)}]
    recent_budget = max(128, int(input_budget * recent_scale) - message_tokens(counter, messages) - counter.count(user_text) - 32)
    recent = []
    used = 0
    rows = list(db.query("SELECT * FROM turns ORDER BY id DESC LIMIT 80"))
    if user_text.strip() and rows and rows[0]["role"] == "user" and rows[0]["content"].strip() == user_text.strip():
        rows = rows[1:]
    previous = None
    for row in rows:
        if row["role"] not in {"user", "assistant"}:
            continue
        key = (row["role"], row["content"].strip().lower())
        if key == previous:
            continue
        previous = key
        cost = counter.count(row["content"])
        if recent and used + cost > recent_budget:
            break
        recent.append({"role": row["role"], "content": row["content"]})
        used += cost
    messages.extend(reversed(recent))
    if user_text.strip():
        messages.append({"role": "user", "content": user_text})
    while message_tokens(counter, messages) > input_budget and len(messages) > 2:
        # Drop the oldest non-system message that is not the latest user turn.
        for index, message in enumerate(messages):
            if message["role"] != "system" and index != len(messages) - 1:
                del messages[index]
                break
        else:
            break
    return messages


def over_budget(db, counter: Counter, input_budget: int) -> bool:
    turns = db.uncompacted_turns()
    total = sum(counter.count(row["content"]) for row in turns)
    return total > input_budget


def under_pressure(db, counter: Counter, input_budget: int) -> bool:
    turns = db.uncompacted_turns()
    total = sum(counter.count(row["content"]) for row in turns)
    return total > int(input_budget * 0.70)


def extractive_summary(previous: str, turns: list) -> dict:
    lines = [previous.strip()] if previous else []
    for turn in turns:
        content = re.sub(r"\s+", " ", turn["content"]).strip()
        if content:
            lines.append(f"{turn['role']}: {content[:240]}")
    text = "\n".join(line for line in lines if line)
    if len(text) > 2000:
        text = text[-2000:]
    return {"summary": text, "facts": []}


def compact(db, counter: Counter, input_budget: int, summarizer=None) -> bool:
    turns = list(db.uncompacted_turns())
    if not turns:
        return False
    total = sum(counter.count(row["content"]) for row in turns)
    if total <= input_budget:
        return False
    summarizer = summarizer or extractive_summary
    chosen = []
    running = 0
    target = total - int(input_budget * 0.5)
    for turn in turns[:-1] or turns:
        chosen.append(turn)
        running += counter.count(turn["content"])
        if running >= max(target, 1) and len(chosen) < len(turns):
            break
    if not chosen:
        chosen = turns[:1]
    result = summarizer(db.latest_summary(), chosen)
    summary = str(result.get("summary") or "").strip()
    if not summary:
        summary = extractive_summary(db.latest_summary(), chosen)["summary"]
    through = int(chosen[-1]["id"])
    db.insert_summary(summary, through)
    for fact in result.get("facts") or []:
        text = str(fact).strip()
        if text:
            db.insert_fact(text, pinned=1)
    db.mark_compacted([int(turn["id"]) for turn in chosen])
    return True
