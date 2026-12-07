"""Text-only VERA. Run with `python -m vera.chat`.

Conversations live in the same database as the rest of her memory.
There is no microphone, voice, or scheduler in this mode.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from vera.config import load_config
from vera.memory.db import Database
from vera.memory.embed import make_embedder
from vera.tools.build import build_registry
from vera.tools.registry import ToolContext
from vera.web.server import _safe

log = logging.getLogger("vera.chat")
_HISTORY = 24
# Older lines stay on screen. Only a slice goes back into the model, so the new reply has the window.
_HISTORY_CHARS = 8000
# Negative means she writes until she stops, then continues if the context window fills.
CHAT_REPLY_TOKENS = -1


class ChatApp:
    def __init__(self) -> None:
        self.config = load_config()
        self.db = Database(self.config.db_path)
        self.db.seed_foods()
        self.embedder = make_embedder()
        self.registry = build_registry(
            ToolContext(self.db, self.embedder, self.config.root, self.config.plugins_path)
        )
        self.brain = None
        self.stop = threading.Event()
        self._lock = threading.Lock()

    def warm(self) -> None:
        if os.environ.get("VERA_NO_BRAIN") == "1":
            return
        from vera.brain.client import BrainClient

        self.brain = BrainClient(self.config)
        try:
            self.brain.ensure()
        except Exception:
            log.exception("model failed to start")

    def status(self) -> dict:
        brain = self.brain
        ready = bool(brain is not None and getattr(brain, "ready", False))
        error = str(getattr(brain, "error", "") or "") if brain is not None else ""
        if os.environ.get("VERA_NO_BRAIN") == "1":
            state = "off"
        elif ready:
            state = "ready"
        elif error:
            state = "error"
        else:
            state = "loading"
        return {"ready": ready, "state": state, "error": error}

    def chats(self) -> list[dict]:
        return [_chat_row(row) for row in self.db.list_chats()]

    def open_chat(self, chat_id: int) -> dict | None:
        return _chat_detail(self.db, chat_id)

    def new_chat(self) -> dict:
        chat_id = self.db.create_chat()
        detail = self.open_chat(chat_id)
        assert detail is not None
        return detail

    def send(self, chat_id: int, text: str) -> dict | None:
        cleaned = " ".join(text.split()).strip()
        if not cleaned or self.db.get_chat(chat_id) is None:
            return None
        with self._lock:
            reply = answer(
                self.db,
                self.embedder,
                self.brain,
                chat_id,
                cleaned,
                CHAT_REPLY_TOKENS,
                self.registry,
            )
        detail = self.open_chat(chat_id)
        assert detail is not None
        detail["reply"] = reply
        return detail

    def run(self) -> None:
        threading.Thread(target=self.warm, name="vera-chat-model", daemon=True).start()
        port = serve(self)
        url = f"http://127.0.0.1:{port}"
        print(f"VERA chat  {url}", flush=True)
        if os.environ.get("VERA_NO_BROWSER") != "1":
            try:
                webbrowser.open(url)
            except Exception:
                log.exception("could not open the chat window")
        signal.signal(signal.SIGINT, lambda *_args: self.stop.set())
        signal.signal(signal.SIGTERM, lambda *_args: self.stop.set())
        try:
            while not self.stop.is_set():
                self.stop.wait(0.5)
        finally:
            if self.brain is not None:
                self.brain.close()
            self.db.close()


def answer(db, embedder, brain, chat_id: int, text: str, max_tokens: int = CHAT_REPLY_TOKENS, registry=None) -> str:
    """Store the line, keep anything worth remembering, and write her reply."""
    from vera.memory.portrait import absorb

    learned = absorb(db, embedder, text)
    chat = db.get_chat(chat_id)
    db.add_chat_message(chat_id, "user", text)
    if chat is not None and chat["title"] == "New chat":
        db.rename_chat(chat_id, _title_from(text))
    spoken = _reply(db, brain, chat_id, learned, max_tokens, registry)
    db.add_chat_message(chat_id, "assistant", spoken)
    return spoken


def _reply(db, brain, chat_id: int, learned: str | None, max_tokens: int, registry=None) -> str:
    ready = brain is not None and bool(getattr(brain, "ready", False))
    if not ready:
        if learned:
            return learned
        return "The model isn't in yet. Ask me again in a moment and I'll answer properly."
    messages = _prompt(db, chat_id, registry)
    try:
        spoken = _complete(brain, messages, max_tokens, registry)
    except Exception as exc:
        log.exception("chat reply failed")
        if learned:
            return learned
        return f"I kept what you said. {exc}"
    if spoken:
        return spoken
    if learned:
        return learned
    return "Ask me once more. I missed the actual question."


def _complete(brain, messages: list[dict], max_tokens: int, registry) -> str:
    from vera.brain.loop import json_calls

    for _ in range(4):
        result = brain.complete(messages, max_tokens)
        calls = list(getattr(result, "tool_calls", []) or [])
        if not calls or registry is None:
            return str(getattr(result, "text", result) or "").strip()
        messages.append({"role": "assistant", "content": json_calls(result)})
        for call in calls:
            payload = registry.call(call.name, call.arguments)
            text = str(payload.get("text") or "")
            messages.append({"role": "user", "content": f"Tool {call.name} returned: {text}"})
            if payload.get("restart"):
                return text
    return "I stopped after several tool calls."


def _prompt(db, chat_id: int, registry=None) -> list[dict]:
    from vera.cognition.persona import character, levels
    from vera.memory.portrait import known_as

    mood = db.meta("mood") or "steady"
    name = known_as(db)
    who = f" The person you look after is {name}." if name else ""
    facts = [str(row["text"]) for row in reversed(list(db.facts(8)))]
    known = f" What you already know: {' '.join(facts)}" if facts else ""
    tools = ""
    if registry is not None:
        tools = (
            " You have every tool below. None of them need a microphone. "
            "Log a meal with log_meal, a weight with log_weight, a reminder with set_reminder, "
            "and a fact with remember_fact. "
            "Use the calendar tools for an event, the check tools for a recurring check, "
            "recall for saved memory, and search_web for news or public facts you do not already have. "
            "A feeling, or a question you can already answer, does not need a tool. "
            "When they ask you to save the answer, call write_markdown with the full markdown and a short title, "
            "then tell them the file path. The reply in this chat still has to contain the complete answer. "
            "When you need a tool, reply with only a JSON object of the form "
            '{"tool": "name", "arguments": {}} and no other words. '
            f"Tools:\n{registry.catalog(arguments=True)}\n"
        )
    system = (
        f"{character(mood, levels(db))}{who} "
        "This is a written chat. There is no microphone and nobody else is speaking. "
        "There is no length limit. Write the complete answer in this reply and finish the thought. "
        "Separate sections with a blank line. Do not draw lines of dashes, equals signs, underscores, or asterisks. "
        f"{tools}"
        f"{known}"
    )
    messages = [{"role": "system", "content": system}]
    for row in _recent(db.chat_messages(chat_id)):
        messages.append({"role": str(row["role"]), "content": str(row["content"])})
    return messages


def _recent(rows) -> list:
    chosen = []
    used = 0
    for row in reversed(list(rows)[-_HISTORY:]):
        content = str(row["content"])
        if chosen and used + len(content) > _HISTORY_CHARS:
            break
        chosen.append(row)
        used += len(content)
    chosen.reverse()
    return chosen


def _title_from(text: str) -> str:
    line = " ".join(text.split())
    if len(line) <= 48:
        return line or "New chat"
    return line[:47].rstrip() + "..."


def _chat_row(row) -> dict:
    return {
        "id": int(row["id"]),
        "title": str(row["title"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _chat_detail(db, chat_id: int) -> dict | None:
    row = db.get_chat(chat_id)
    if row is None:
        return None
    detail = _chat_row(row)
    detail["messages"] = [
        {
            "id": int(message["id"]),
            "role": str(message["role"]),
            "content": str(message["content"]),
            "created_at": str(message["created_at"]),
        }
        for message in db.chat_messages(chat_id)
    ]
    return detail


def serve(app: ChatApp, host: str = "127.0.0.1", port: int = 8780) -> int:
    preferred = port
    last_error: OSError | None = None
    for candidate in range(preferred, preferred + 10):
        try:
            httpd = ThreadingHTTPServer((host, candidate), _handler(app))
            break
        except OSError as exc:
            last_error = exc
    else:
        raise OSError(f"No free port for the chat window near {preferred}") from last_error
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, name="vera-chat", daemon=True).start()

    def watch() -> None:
        app.stop.wait()
        httpd.shutdown()

    threading.Thread(target=watch, name="vera-chat-stop", daemon=True).start()
    return int(httpd.server_address[1])


def _handler(app: ChatApp):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args) -> None:
            return

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/api/status":
                self._json(200, app.status())
                return
            if path == "/api/chats":
                self._json(200, {"chats": app.chats()})
                return
            if path.startswith("/api/chats/"):
                detail = app.open_chat(_chat_id(path))
                if detail is None:
                    self._json(404, {"error": "not found"})
                    return
                self._json(200, detail)
                return
            if path == "/":
                self._file("/chat.html")
                return
            self._file(path)

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            if path == "/api/chats":
                self._json(201, app.new_chat())
                return
            if path.startswith("/api/chats/"):
                try:
                    payload = self._body()
                except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
                    self._json(400, {"error": "bad json"})
                    return
                detail = app.send(_chat_id(path), str(payload.get("text") or ""))
                if detail is None:
                    self._json(400, {"error": "say something in an open chat"})
                    return
                self._json(200, detail)
                return
            self._json(404, {"error": "not found"})

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(length) if length else b""
            payload = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(payload, dict):
                raise ValueError("expected an object")
            return payload

        def _file(self, path: str) -> None:
            file = _safe(path)
            if file is None:
                self._send(404, b"Not found", "text/plain; charset=utf-8")
                return
            kind = _kind(file)
            self._send(200, file.read_bytes(), kind)

        def _json(self, status: int, payload: dict) -> None:
            self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json")

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

    return Handler


def _chat_id(path: str) -> int:
    token = path.removeprefix("/api/chats/").split("/", 1)[0]
    try:
        return int(token)
    except ValueError:
        return 0


def _kind(file: Path) -> str:
    if file.suffix == ".js":
        return "text/javascript; charset=utf-8"
    if file.suffix == ".css":
        return "text/css; charset=utf-8"
    if file.suffix == ".html":
        return "text/html; charset=utf-8"
    if file.suffix == ".woff2":
        return "font/woff2"
    return "application/octet-stream"


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    ChatApp().run()


if __name__ == "__main__":
    main()
