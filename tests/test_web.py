import json
import threading
import urllib.request

import numpy as np

from vera.activity import disable, enable, note, publish
from vera.voice.clips import SpeechClips
from vera.web.server import serve


def test_notes_and_replies_are_kept_for_the_window():
    enable(lambda *_args, **_kwargs: None)
    try:
        note("listening  microphone open")
        note("listening  microphone open")
        spoken = publish("reply", "Logged 82.4 kilograms.")
    finally:
        disable()
    assert spoken is not None
    assert spoken["kind"] == "reply"
    assert "82.4" in spoken["text"]


def test_window_serves_the_orb_and_accepts_a_line():
    enable(lambda *_args, **_kwargs: None)
    seen = []
    stop = threading.Event()
    try:
        port = serve(lambda text: seen.append(text), stop, port=0)
        page = urllib.request.urlopen(f"http://127.0.0.1:{port}/").read().decode()
        orb = urllib.request.urlopen(f"http://127.0.0.1:{port}/holo-orb.js").read()
        body = json.dumps({"text": "My weight is 82.4 kilos"}).encode()
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/say",
            data=body,
            headers={"Content-Type": "application/json"},
        )
        sent = urllib.request.urlopen(request)
        for _ in range(20):
            if seen:
                break
            stop.wait(0.05)
    finally:
        stop.set()
        disable()
    assert "Vera" in page
    assert 'id="caption"' in page
    assert 'id="transfer"' in page
    assert "showProgress" in page
    assert "preset: \"jarvis\"" in page
    assert 'id="model-name"' in page
    assert 'id="space"' in page
    assert 'id="sky"' in page
    assert 'id="rings"' not in page
    assert "Probe" in page
    assert 'id="clips"' in page
    assert "vera-window-layout" in page
    assert "uplink" not in page.lower()
    assert "VX-01" not in page
    assert "function gazeFor" in page
    assert "thinking:" in page and "#6aa6ff" in page
    assert b"class HoloOrb" in orb
    assert sent.status == 202
    assert seen == ["My weight is 82.4 kilos"]


def test_persona_levels_can_be_posted():
    saved = []
    stop = threading.Event()

    def on_persona(payload):
        saved.append(payload)
        return {"humor": 8, "dramatic": 2, "empathy": 6, "warmth": 5, "blunt": 4}

    try:
        port = serve(lambda text: None, stop, port=0, on_persona=on_persona)
        body = json.dumps({"humor": 8}).encode()
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/persona",
            data=body,
            headers={"Content-Type": "application/json"},
        )
        sent = urllib.request.urlopen(request)
        payload = json.loads(sent.read().decode())
    finally:
        stop.set()
    assert sent.status == 200
    assert saved == [{"humor": 8}]
    assert payload["humor"] == 8


def test_saved_speech_can_be_fetched(tmp_path):
    clips = SpeechClips(tmp_path)
    tone = np.array([0.0, 0.2, -0.2, 0.1], dtype=np.float32)
    saved = clips.save(tone, 24000, "Hello there.")
    stop = threading.Event()
    try:
        port = serve(lambda text: None, stop, port=0, clips=clips)
        listing = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/speech").read().decode())
        audio = urllib.request.urlopen(f"http://127.0.0.1:{port}/speech/{saved['id']}")
        missing = urllib.request.urlopen(f"http://127.0.0.1:{port}/speech/not-a-clip")
    except urllib.error.HTTPError as exc:
        missing = exc
    finally:
        stop.set()
    assert listing[0]["text"] == "Hello there."
    assert audio.status == 200
    assert audio.headers.get("Content-Type") == "audio/wav"
    assert audio.read().startswith(b"RIFF")
    assert missing.code == 404
