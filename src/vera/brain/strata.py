"""Talk to a Strata server. Strata keeps the model; VERA only sends the chat."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from vera.brain.protocol import BrainCrash, BrainUnavailable


def endpoint(explicit: str = "") -> str:
    raw = explicit or os.environ.get("VERA_STRATA_URL", "http://127.0.0.1:8080/v1")
    return raw.rstrip("/")


def probe(url: str, timeout: float = 3) -> tuple[bool, str, list[str]]:
    """Return whether Strata is answering, an error line, and the model names it lists."""
    try:
        payload = _get(f"{url}/models", timeout)
    except BrainUnavailable as exc:
        return False, str(exc), []
    rows = payload.get("data") if isinstance(payload, dict) else None
    names = []
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and row.get("id"):
                names.append(str(row["id"]))
    return True, "", names


def choose_model(wanted: str, names: list[str]) -> str:
    """Use the configured name when Strata has it, otherwise the pack it is serving."""
    if not names:
        return wanted
    if wanted in names:
        return wanted
    folded = wanted.lower()
    for name in names:
        if name.lower() == folded or (folded and folded in name.lower()):
            return name
    for name in names:
        low = name.lower()
        if ("qwen4" in folded and "qwen4" in low) or ("sq-10" in folded and "sq-10" in low):
            return name
    return names[0]


def complete(url: str, model: str, messages: list[dict], max_tokens: int, timeout: int = 180) -> str:
    body = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0.7,
        "top_p": 0.8,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    try:
        payload = _post(f"{url}/chat/completions", body, timeout)
    except BrainUnavailable as exc:
        raise BrainCrash(str(exc)) from exc
    choices = payload.get("choices") if isinstance(payload, dict) else None
    if not choices:
        raise BrainCrash("Strata returned no reply.")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    text = ""
    if isinstance(message, dict):
        text = str(message.get("content") or "")
    if not text and isinstance(choices[0], dict):
        text = str(choices[0].get("text") or "")
    return text


def _get(url: str, timeout: float) -> dict:
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    return _read(request, timeout)


def _post(url: str, body: dict, timeout: int) -> dict:
    data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    return _read(request, timeout)


def _read(request: urllib.request.Request, timeout: float) -> dict:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise BrainUnavailable(f"Strata answered {exc.code}. {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise BrainUnavailable(
            "Strata is not answering. Run `python -m vera.setup_strata` once, then start VERA again."
        ) from exc
    try:
        payload = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        raise BrainUnavailable("Strata did not return JSON.") from exc
    if not isinstance(payload, dict):
        raise BrainUnavailable("Strata did not return an object.")
    return payload
