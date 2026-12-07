import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

from vera.brain.client import BrainClient
from vera.brain.strata import choose_model, complete, endpoint, probe


def test_strata_round_trip():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args) -> None:
            return

        def do_GET(self) -> None:
            body = json.dumps({"data": [{"id": "qwen4-abliterated"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0") or 0)
            self.rfile.read(length)
            body = json.dumps({"choices": [{"message": {"content": "Hello from Strata."}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread_port = server.server_address[1]
    import threading

    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{thread_port}/v1"
        ready, error, names = probe(url)
        assert choose_model("qwen4-35b-a3b", ["Qwen4-35B-A3B-Compact"]) == "Qwen4-35B-A3B-Compact"
        assert ready and not error and names == ["qwen4-abliterated"]
        assert complete(url, "qwen4-abliterated", [{"role": "user", "content": "Hi"}], 16) == "Hello from Strata."
        config = SimpleNamespace(profile=SimpleNamespace(runtime="strata", model="qwen4-abliterated"))
        client = BrainClient(config)
        import os

        os.environ["VERA_STRATA_URL"] = url
        try:
            client.ensure()
            assert client.ready
            result = client.complete([{"role": "user", "content": "Hi"}], 16)
        finally:
            os.environ.pop("VERA_STRATA_URL", None)
        assert result.text == "Hello from Strata."
        assert endpoint() == "http://127.0.0.1:8080/v1"
    finally:
        server.shutdown()
