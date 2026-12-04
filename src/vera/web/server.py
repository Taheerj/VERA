from __future__ import annotations

import json
import mimetypes
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from vera.activity import history, subscribe, unsubscribe

STATIC = Path(__file__).resolve().parent / "static"
mimetypes.add_type("font/woff2", ".woff2")


def serve(on_text, stop: threading.Event, host: str = "127.0.0.1", port: int = 8765, on_persona=None, clips=None) -> int:
    """Serve VERA's window. Returns the port it bound."""
    preferred = port
    last_error: OSError | None = None
    for candidate in range(preferred, preferred + 10):
        try:
            httpd = ThreadingHTTPServer((host, candidate), _handler(on_text, stop, on_persona, clips))
            break
        except OSError as exc:
            last_error = exc
    else:
        raise OSError(f"No free port for the VERA window near {preferred}") from last_error
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, name="vera-web", daemon=True).start()

    def watch() -> None:
        stop.wait()
        httpd.shutdown()

    threading.Thread(target=watch, name="vera-web-stop", daemon=True).start()
    return int(httpd.server_address[1])


def _handler(on_text, stop: threading.Event, on_persona=None, clips=None):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args) -> None:
            return

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/events":
                self._events()
                return
            if path == "/speech":
                self._speech_list()
                return
            if path.startswith("/speech/"):
                self._speech_file(path.removeprefix("/speech/"))
                return
            if path == "/":
                path = "/index.html"
            self._file(path)

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            if path == "/persona":
                self._persona()
                return
            if path != "/say":
                self._send(404, b'{"error":"not found"}', "application/json")
                return
            try:
                payload = self._json()
            except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
                self._send(400, b'{"error":"bad json"}', "application/json")
                return
            text = str(payload.get("text") or "").strip()
            if text:
                threading.Thread(target=on_text, args=(text,), daemon=True).start()
            self._send(202, b'{"ok":true}', "application/json")

        def _speech_list(self) -> None:
            rows = clips.list() if clips is not None else []
            body = json.dumps(rows, ensure_ascii=False).encode("utf-8")
            self._send(200, body, "application/json")

        def _speech_file(self, clip_id: str) -> None:
            path = clips.file(clip_id) if clips is not None else None
            if path is None:
                self._send(404, b"Not found", "text/plain; charset=utf-8")
                return
            self._send(200, path.read_bytes(), "audio/wav")

        def _persona(self) -> None:
            if on_persona is None:
                self._send(404, b'{"error":"not found"}', "application/json")
                return
            try:
                payload = self._json()
            except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
                self._send(400, b'{"error":"bad json"}', "application/json")
                return
            try:
                saved = on_persona(payload)
            except Exception:
                self._send(500, b'{"error":"could not save"}', "application/json")
                return
            body = json.dumps(saved, ensure_ascii=False).encode("utf-8")
            self._send(200, body, "application/json")

        def _json(self) -> dict:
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
            body = file.read_bytes()
            kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            if file.suffix == ".js":
                kind = "text/javascript; charset=utf-8"
            elif file.suffix == ".css":
                kind = "text/css; charset=utf-8"
            elif file.suffix == ".html":
                kind = "text/html; charset=utf-8"
            self._send(200, body, kind)

        def _events(self) -> None:
            inbox = subscribe()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                backlog = history()
                seen = {event["id"] for event in backlog}
                for event in backlog:
                    self._write_event(event)
                self.wfile.flush()
                while not stop.is_set():
                    try:
                        event = inbox.get(timeout=1)
                    except Exception:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                        continue
                    if event["id"] in seen:
                        continue
                    seen.add(event["id"])
                    self._write_event(event)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                return
            finally:
                unsubscribe(inbox)

        def _write_event(self, event: dict) -> None:
            data = json.dumps(event, ensure_ascii=False).encode("utf-8")
            self.wfile.write(b"data: " + data + b"\n\n")

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

    return Handler


def _safe(url_path: str) -> Path | None:
    relative = url_path.lstrip("/")
    if not relative or ".." in Path(relative).parts:
        return None
    root = STATIC.resolve()
    candidate = (root / relative).resolve()
    if candidate != root and root not in candidate.parents:
        return None
    if not candidate.is_file():
        return None
    return candidate
