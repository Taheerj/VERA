import sys
import types

import numpy as np

from vera.voice.stt import Transcriber


def test_mac_transcription_sends_samples_instead_of_a_file(monkeypatch):
    captured = {}

    def transcribe(audio, **kwargs):
        captured["audio"] = audio
        captured["kwargs"] = kwargs
        return {"text": " hey vera "}

    module = types.ModuleType("mlx_whisper")
    module.transcribe = transcribe
    monkeypatch.setitem(sys.modules, "mlx_whisper", module)
    monkeypatch.setattr("vera.voice.stt.sys.platform", "darwin")
    monkeypatch.setattr("vera.voice.stt.platform.machine", lambda: "arm64")

    text = Transcriber().transcribe(np.linspace(-0.2, 0.2, 8000, dtype=np.float32), 8000)

    assert text == "hey vera"
    assert isinstance(captured["audio"], np.ndarray)
    assert captured["audio"].dtype == np.float32
    assert captured["audio"].shape == (16000,)
    assert captured["kwargs"]["path_or_hf_repo"] == "mlx-community/whisper-large-v3-turbo"
    assert "beam_size" not in captured["kwargs"]
    assert captured["kwargs"]["temperature"] == 0.0
    assert "initial_prompt" not in captured["kwargs"]
    assert abs(float(np.max(np.abs(captured["audio"]))) - 0.3) < 0.05


def _speech():
    audio = np.zeros(16000, dtype=np.float32)
    audio[2000:5000] = np.sin(np.linspace(0, 80, 3000)).astype(np.float32) * 0.2
    audio[8000:12000] = np.sin(np.linspace(0, 120, 4000)).astype(np.float32) * 0.25
    return audio


def test_room_noise_is_not_transcribed(monkeypatch):
    def transcribe(audio, **kwargs):
        raise AssertionError("noise should not reach the model")

    module = types.ModuleType("mlx_whisper")
    module.transcribe = transcribe
    monkeypatch.setitem(sys.modules, "mlx_whisper", module)
    monkeypatch.setattr("vera.voice.stt.sys.platform", "darwin")
    monkeypatch.setattr("vera.voice.stt.platform.machine", lambda: "arm64")

    text = Transcriber().transcribe(np.full(16000, 0.02, dtype=np.float32), 16000)
    assert text == ""


def test_a_made_up_sentence_from_silence_is_dropped(monkeypatch):
    def transcribe(audio, **kwargs):
        return {
            "text": " I went to the shop this morning.",
            "segments": [
                {
                    "text": " I went to the shop this morning.",
                    "no_speech_prob": 0.82,
                    "avg_logprob": -0.4,
                }
            ],
        }

    module = types.ModuleType("mlx_whisper")
    module.transcribe = transcribe
    monkeypatch.setitem(sys.modules, "mlx_whisper", module)
    monkeypatch.setattr("vera.voice.stt.sys.platform", "darwin")
    monkeypatch.setattr("vera.voice.stt.platform.machine", lambda: "arm64")

    assert Transcriber().transcribe(_speech(), 16000) == ""


def test_a_repeated_sentence_from_noise_is_dropped(monkeypatch):
    def transcribe(audio, **kwargs):
        return {"text": " What is going on in here?" * 4}

    module = types.ModuleType("mlx_whisper")
    module.transcribe = transcribe
    monkeypatch.setitem(sys.modules, "mlx_whisper", module)
    monkeypatch.setattr("vera.voice.stt.sys.platform", "darwin")
    monkeypatch.setattr("vera.voice.stt.platform.machine", lambda: "arm64")

    assert Transcriber().transcribe(_speech(), 16000) == ""


def test_one_real_sentence_is_kept(monkeypatch):
    def transcribe(audio, **kwargs):
        return {
            "text": " What is going on in here?",
            "segments": [{"text": " What is going on in here?", "no_speech_prob": 0.05, "avg_logprob": -0.3}],
        }

    module = types.ModuleType("mlx_whisper")
    module.transcribe = transcribe
    monkeypatch.setitem(sys.modules, "mlx_whisper", module)
    monkeypatch.setattr("vera.voice.stt.sys.platform", "darwin")
    monkeypatch.setattr("vera.voice.stt.platform.machine", lambda: "arm64")

    assert Transcriber().transcribe(_speech(), 16000) == "What is going on in here?"


def test_a_repeated_word_from_noise_is_dropped(monkeypatch):
    def transcribe(audio, **kwargs):
        return {"text": " very" * 30}

    module = types.ModuleType("mlx_whisper")
    module.transcribe = transcribe
    monkeypatch.setitem(sys.modules, "mlx_whisper", module)
    monkeypatch.setattr("vera.voice.stt.sys.platform", "darwin")
    monkeypatch.setattr("vera.voice.stt.platform.machine", lambda: "arm64")

    assert Transcriber().transcribe(_speech(), 16000) == ""
