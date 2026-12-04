import queue
import sys
import threading
import types

import numpy as np

from vera.activity import disable, enable
from vera.voice.listener import Listener
from vera.voice.clips import SpeechClips
from vera.voice.tts import STREAM_INTERVAL, Speaker, _qwen_speaker
from vera.voice.vad import ENERGY_THRESHOLD, EnergyVad


def test_an_old_kokoro_name_uses_serena():
    assert _qwen_speaker("af_bella") == "Serena"
    assert _qwen_speaker("uncle fu") == "Uncle_Fu"
    assert _qwen_speaker("Ono Anna") == "Ono_Anna"


def test_mac_speech_uses_the_qwen_voice(monkeypatch):
    captured = {}

    class Result:
        audio = np.array([0.0, 0.2, -0.2], dtype=np.float32)
        sample_rate = 24000

    class Model:
        def generate_custom_voice(self, **kwargs):
            captured.update(kwargs)
            return [Result()]

    utils = types.ModuleType("mlx_audio.tts.utils")
    utils.load_model = lambda name: Model()
    monkeypatch.setitem(sys.modules, "mlx_audio", types.ModuleType("mlx_audio"))
    monkeypatch.setitem(sys.modules, "mlx_audio.tts", types.ModuleType("mlx_audio.tts"))
    monkeypatch.setitem(sys.modules, "mlx_audio.tts.utils", utils)
    monkeypatch.setattr("vera.voice.tts.sys.platform", "darwin")
    monkeypatch.setattr("vera.voice.tts.platform.machine", lambda: "arm64")

    audio, rate = Speaker("Serena")._synthesize("Hello there.")

    assert rate == 24000
    assert audio.shape == (3,)
    assert captured["speaker"] == "Serena"
    assert captured["language"] == "English"
    assert captured["stream"] is True
    assert captured["streaming_interval"] == STREAM_INTERVAL
    assert "Hello there." == captured["text"]


def test_the_first_words_play_before_the_rest_are_ready(monkeypatch):
    started = threading.Event()
    order = []

    class Result:
        audio = np.ones(4, dtype=np.float32)
        sample_rate = 24000

    class Model:
        def generate_custom_voice(self, **kwargs):
            yield Result()
            if not started.wait(2):
                order.append("late")
            order.append("rest")
            yield Result()

    utils = types.ModuleType("mlx_audio.tts.utils")
    utils.load_model = lambda name: Model()
    monkeypatch.setitem(sys.modules, "mlx_audio", types.ModuleType("mlx_audio"))
    monkeypatch.setitem(sys.modules, "mlx_audio.tts", types.ModuleType("mlx_audio.tts"))
    monkeypatch.setitem(sys.modules, "mlx_audio.tts.utils", utils)
    monkeypatch.setattr("vera.voice.tts.sys.platform", "darwin")
    monkeypatch.setattr("vera.voice.tts.platform.machine", lambda: "arm64")

    def play_pieces(self, pieces):
        item = pieces.get()
        order.append("play")
        started.set()
        while pieces.get() is not None:
            pass
        return item is not None

    monkeypatch.setattr(Speaker, "_play_pieces", play_pieces)
    Speaker("Ono_Anna").speak("Hello there.")
    assert order[0] == "play"


def test_a_spoken_reply_is_saved(tmp_path, monkeypatch):
    class Result:
        audio = np.ones(4, dtype=np.float32)
        sample_rate = 24000

    class Model:
        def generate_custom_voice(self, **kwargs):
            yield Result()
            yield Result()

    utils = types.ModuleType("mlx_audio.tts.utils")
    utils.load_model = lambda name: Model()
    monkeypatch.setitem(sys.modules, "mlx_audio", types.ModuleType("mlx_audio"))
    monkeypatch.setitem(sys.modules, "mlx_audio.tts", types.ModuleType("mlx_audio.tts"))
    monkeypatch.setitem(sys.modules, "mlx_audio.tts.utils", utils)
    monkeypatch.setattr("vera.voice.tts.sys.platform", "darwin")
    monkeypatch.setattr("vera.voice.tts.platform.machine", lambda: "arm64")

    def play_pieces(self, pieces):
        while pieces.get() is not None:
            pass
        return True

    monkeypatch.setattr(Speaker, "_play_pieces", play_pieces)
    saved = []
    clips = SpeechClips(tmp_path)
    Speaker("Ono_Anna", clips=clips, on_clip=saved.append).speak("Hello there.")
    assert clips.list()[0]["text"] == "Hello there."
    assert saved[0]["id"] == clips.list()[0]["id"]


def test_playback_lets_the_last_word_finish(monkeypatch):
    opened = {}

    class Stream:
        latency = 0.8

        def __init__(self, **kwargs):
            self.writes = []
            opened["stream"] = self

        def start(self):
            return None

        def write(self, data):
            self.writes.append(int(np.asarray(data).reshape(-1).shape[0]))

        def stop(self):
            return None

        def close(self):
            return None

    module = types.ModuleType("sounddevice")
    module.OutputStream = Stream
    monkeypatch.setitem(sys.modules, "sounddevice", module)

    pieces = queue.Queue()
    pieces.put((np.ones(240, dtype=np.float32), 24000))
    pieces.put(None)
    assert Speaker("Sohee")._play_pieces(pieces)
    assert opened["stream"].writes[-1] == 24000


def test_quiet_speech_crosses_the_microphone_gate():
    vad = EnergyVad()
    assert vad.threshold == ENERGY_THRESHOLD
    quiet = np.full(512, 0.008, dtype=np.float32)
    silence = np.zeros(512, dtype=np.float32)
    hiss = np.full(512, 0.0004, dtype=np.float32)
    faint_pcm = np.full(512, 400, dtype=np.int16)
    assert vad.is_speech(quiet)
    assert vad.is_speech(faint_pcm)
    assert not vad.is_speech(silence)
    assert not vad.is_speech(hiss)


def test_a_transcription_is_printed():
    lines = []
    enable(lambda message, flush=False: lines.append(message))
    try:
        listener = Listener("hey vera", lambda _text: None, None)
        listener._transcriber.transcribe = lambda _samples, _rate: "what's going on"
        listener._handle(np.zeros(8, dtype=np.float32))
    finally:
        disable()
    assert any("transcribing  what's going on" in line for line in lines)
