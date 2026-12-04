from __future__ import annotations

import json
import re
from dataclasses import dataclass


class BrainUnavailable(RuntimeError):
    pass


class BrainCrash(RuntimeError):
    pass


@dataclass
class ToolCall:
    name: str
    arguments: dict


@dataclass
class BrainResult:
    text: str
    tool_calls: list[ToolCall]


def strip_thinking(text: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I)
    cleaned = re.sub(r"<\|.*?\|>", "", cleaned, flags=re.S)
    return cleaned.strip()


def parse_response(text: str) -> BrainResult:
    raw = strip_thinking(text)
    candidate = raw
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, flags=re.S)
    if fenced:
        candidate = fenced.group(1)
    elif "{" in raw and "}" in raw:
        candidate = raw[raw.find("{") : raw.rfind("}") + 1]
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError:
        return BrainResult(text=raw, tool_calls=[])
    calls: list[ToolCall] = []
    if isinstance(data, dict) and isinstance(data.get("tool"), str):
        arguments = data.get("arguments") or {}
        if not isinstance(arguments, dict):
            arguments = {}
        calls.append(ToolCall(data["tool"], arguments))
    elif isinstance(data, dict) and isinstance(data.get("tool_calls"), list):
        for item in data["tool_calls"]:
            if isinstance(item, dict) and isinstance(item.get("tool"), str):
                arguments = item.get("arguments") or {}
                if not isinstance(arguments, dict):
                    arguments = {}
                calls.append(ToolCall(item["tool"], arguments))
    if not calls:
        return BrainResult(text=raw, tool_calls=[])
    return BrainResult(text="", tool_calls=calls)
