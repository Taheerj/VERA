from __future__ import annotations

import queue
import threading
from datetime import datetime

_lock = threading.Lock()
_writer = None
_last = ""
_next_id = 1
_history: list[dict] = []
_listeners: list[queue.Queue] = []
_keeper = None


def enable(writer=print) -> None:
    global _writer
    _writer = writer


def keep(fn) -> None:
    """Persist each new activity line. The callable receives a kind and the text."""
    global _keeper
    _keeper = fn


def disable() -> None:
    global _writer, _last, _keeper
    with _lock:
        _writer = None
        _keeper = None
        _last = ""
        _history.clear()
        _listeners.clear()


def history() -> list[dict]:
    with _lock:
        return list(_history)


def subscribe() -> queue.Queue:
    inbox: queue.Queue = queue.Queue(maxsize=200)
    with _lock:
        _listeners.append(inbox)
    return inbox


def unsubscribe(inbox: queue.Queue) -> None:
    with _lock:
        if inbox in _listeners:
            _listeners.remove(inbox)


def publish(kind: str, text: str) -> dict | None:
    visible = text.strip()
    if not visible:
        return None
    stamp = datetime.now().astimezone().strftime("%H:%M:%S")
    with _lock:
        event = _remember(kind, visible, stamp)
        listeners = list(_listeners)
    _fanout(listeners, event)
    return event


def note(message: str, repeat: bool = False) -> None:
    """Print one line of what VERA is doing. Repeated lines stay quiet."""
    global _last
    text = message.strip()
    if not text:
        return
    with _lock:
        if _writer is None:
            return
        if text == _last and not repeat:
            return
        _last = text
        stamp = datetime.now().astimezone().strftime("%H:%M:%S")
        _writer(f"{stamp}  {text}", flush=True)
        event = _remember("activity", text, stamp)
        listeners = list(_listeners)
    _fanout(listeners, event)
    _keep("did", text)


def _remember(kind: str, text: str, stamp: str) -> dict:
    global _next_id
    event = {"id": _next_id, "kind": kind, "text": text, "time": stamp}
    _next_id += 1
    _history.append(event)
    if len(_history) > 200:
        del _history[:-200]
    return event


def _keep(kind: str, text: str) -> None:
    keeper = _keeper
    if keeper is None:
        return
    try:
        keeper(kind, text)
    except Exception:
        return


def _fanout(listeners: list[queue.Queue], event: dict) -> None:
    for inbox in listeners:
        try:
            inbox.put_nowait(event)
        except queue.Full:
            try:
                inbox.get_nowait()
            except queue.Empty:
                pass
            try:
                inbox.put_nowait(event)
            except queue.Full:
                continue
