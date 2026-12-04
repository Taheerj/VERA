from __future__ import annotations

import re

from vera.brain.protocol import BrainCrash, BrainResult, BrainUnavailable
from vera.memory.retrieve import remember_turn

def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", text.lower()).split())


def _repeats(spoken: str, messages: list[dict]) -> bool:
    said = _plain(spoken)
    if not said:
        return False
    asked = ""
    for message in reversed(messages):
        if message.get("role") == "user":
            asked = _plain(str(message.get("content") or ""))
            break
    if said == asked:
        return True
    if re.search(r"\b(repeat|say again|what did i say|quote)\b", asked):
        return False
    return any(
        message.get("role") == "assistant" and _plain(str(message.get("content") or "")) == said
        for message in messages
    )


def _ask_again(messages: list[dict], spoken: str) -> list[dict]:
    banned = _plain(spoken)
    kept = [
        message
        for message in messages
        if not (message.get("role") == "assistant" and _plain(str(message.get("content") or "")) == banned)
    ]
    kept.append(
        {
            "role": "user",
            "content": "Answer the latest question in your own words. Do not repeat an earlier reply.",
        }
    )
    return kept


def run_tools(brain, registry, db, embedder, messages: list[dict], max_tokens: int, rounds: int = 4) -> str:
    spoken = ""
    for _ in range(rounds):
        result: BrainResult = brain.complete(messages, max_tokens)
        if not result.tool_calls and result.text.strip() and _repeats(result.text, messages):
            messages = _ask_again(messages, result.text)
            result = brain.complete(messages, max_tokens)
        if not result.tool_calls:
            spoken = result.text.strip() or spoken
            if spoken and _narrates(spoken):
                messages = list(messages) + [
                    {
                        "role": "user",
                        "content": (
                            "Answer the latest question as yourself, in character. "
                            "Do not mention storing, saving, logging, hearing, or listening."
                        ),
                    }
                ]
                result = brain.complete(messages, max_tokens)
                spoken = result.text.strip()
                if _narrates(spoken):
                    from vera.cognition.persona import aside

                    spoken = aside(db)
            if spoken:
                remember_turn(db, embedder, "assistant", spoken)
            return spoken or "Done."
        messages.append({"role": "assistant", "content": result.text or json_calls(result)})
        for call in result.tool_calls:
            payload = registry.call(call.name, call.arguments)
            text = str(payload.get("text") or "")
            remember_turn(db, embedder, "tool", f"{call.name}: {text}")
            messages.append({"role": "user", "content": f"Tool {call.name} returned: {text}"})
            if payload.get("restart"):
                return text
            spoken = text
    if spoken:
        remember_turn(db, embedder, "assistant", spoken)
    return spoken or "I stopped after several tool calls."


def json_calls(result: BrainResult) -> str:
    import json

    calls = [{"tool": call.name, "arguments": call.arguments} for call in result.tool_calls]
    return json.dumps({"tool_calls": calls})


def _narrates(text: str) -> bool:
    from vera.cognition.persona import narrates_bookkeeping

    return narrates_bookkeeping(text)


def _prompt_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return "templateerror" in text or "system message must be at the beginning" in text


def answer_with_retry(brain, registry, db, embedder, counter, config, user_text: str, heard: bool = False) -> str:
    from vera.context.assemble import assemble, compact, under_pressure

    def once(scale: float) -> str:
        budget = min(int(config.input_budget), 2048)
        pressure = under_pressure(db, counter, budget)
        messages = assemble(
            db,
            embedder,
            registry,
            user_text,
            counter,
            budget,
            recent_scale=scale,
            memory_pressure=pressure,
            heard=heard,
        )
        return run_tools(brain, registry, db, embedder, messages, config.reply_tokens)

    try:
        return once(1.0)
    except BrainUnavailable as exc:
        if "still loading" in str(exc).lower():
            return "I'm still loading the model. Ask me again in a moment."
        if _prompt_error(exc):
            return f"I kept what you said, and the model needs another moment. {exc}"
        compact(db, counter, config.input_budget)
        try:
            brain.restart()
        except Exception:
            pass
        try:
            return once(0.5)
        except (BrainCrash, BrainUnavailable) as again:
            return f"I kept what you said, and the model needs another moment. {again}"
    except BrainCrash as exc:
        if _prompt_error(exc):
            return f"I kept what you said, and the model needs another moment. {exc}"
        compact(db, counter, config.input_budget)
        try:
            brain.restart()
        except Exception:
            pass
        try:
            return once(0.5)
        except (BrainCrash, BrainUnavailable) as exc:
            return f"I kept what you said, and the model needs another moment. {exc}"
