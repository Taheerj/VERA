from __future__ import annotations

import json
import platform
import queue
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np

from vera.activity import note

# The 1.7B custom-voice model, 4-bit, so it fits beside the language model on a 16 GB Mac.
MAC_VOICE_MODEL = "mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-4bit"
# How much speech to render before the first sound. Same model and sampling either way.
STREAM_INTERVAL = 0.5
# The output buffer is still playing when a write returns. Closing then clips the last word.
_TAIL = 0.35
_QWEN_VOICES = {
    "vivian": "Vivian",
    "serena": "Serena",
    "uncle_fu": "Uncle_Fu",
    "dylan": "Dylan",
    "eric": "Eric",
    "ryan": "Ryan",
    "aiden": "Aiden",
    "ono_anna": "Ono_Anna",
    "sohee": "Sohee",
}


class Speaker:
    def __init__(self, voice: str = "Ono_Anna", model_dir: Path | None = None, clips=None, on_clip=None):
        self.voice = voice
        self.model_dir = model_dir or Path("models")
        self.clips = clips
        self.on_clip = on_clip
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._playing = threading.Event()
        self._kokoro = None
        self._qwen = None
        self._warmed = False
        self._process: subprocess.Popen | None = None
        self.spoken: list[str] = []

    def speaking(self) -> bool:
        return self._playing.is_set()

    def interrupt(self) -> None:
        self._stop.set()
        process = self._process
        if process is not None and process.poll() is None:
            process.terminate()
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass

    def speak(self, text: str) -> None:
        cleaned = " ".join(text.split())
        if not cleaned:
            return
        with self._lock:
            self._stop.clear()
            self._playing.set()
            self.spoken.append(cleaned)
            try:
                if self._speak_qwen(cleaned):
                    return
                samples = self._kokoro_voice(cleaned)
                if samples is None:
                    self._fallback(cleaned)
                    return
                self._play(samples[0], samples[1])
                self._keep(cleaned, [samples])
            finally:
                self._playing.clear()
                self._process = None

    def warm(self) -> None:
        """Compile the voice once, so the first reply does not pay that cost."""
        if not _qwen_machine():
            return
        with self._lock:
            if self._warmed:
                return
            try:
                model = self._load_qwen()
            except Exception:
                return
            if model is None:
                return
            try:
                for _ in model.generate_custom_voice(
                    text="Hello.",
                    speaker=_qwen_speaker(self.voice),
                    language="English",
                    instruct="Speak naturally, in a warm and clear voice.",
                    stream=True,
                    streaming_interval=STREAM_INTERVAL,
                    max_tokens=8,
                ):
                    break
            except Exception:
                return
            self._warmed = True
            note("voice  ready")

    def _synthesize(self, text: str):
        spoken = self._qwen_voice(text)
        if spoken is not None:
            return spoken
        return self._kokoro_voice(text)

    def _speak_qwen(self, text: str) -> bool:
        """Play each rendered piece while the rest of the line is still generating."""
        if not _qwen_machine():
            return False
        pieces: queue.Queue = queue.Queue()
        failed = threading.Event()
        captured: list[tuple[np.ndarray, int]] = []

        def produce() -> None:
            heard = False
            try:
                for piece in self._qwen_pieces(text):
                    heard = True
                    captured.append(piece)
                    pieces.put(piece)
                    if self._stop.is_set():
                        break
                if not heard:
                    failed.set()
            except Exception:
                failed.set()
            finally:
                pieces.put(None)

        threading.Thread(target=produce, name="vera-voice", daemon=True).start()
        played = self._play_pieces(pieces)
        if captured:
            self._keep(text, captured)
        return played or not failed.is_set()

    def _keep(self, text: str, pieces: list[tuple[np.ndarray, int]]) -> None:
        if self.clips is None or not pieces:
            return
        try:
            samples = np.concatenate([piece[0] for piece in pieces])
            clip = self.clips.save(samples, pieces[-1][1], text)
        except Exception:
            return
        if clip is None or self.on_clip is None:
            return
        try:
            self.on_clip(clip)
        except Exception:
            return

    def _qwen_pieces(self, text: str):
        try:
            model = self._load_qwen()
        except Exception:
            return
        if model is None:
            return
        try:
            results = model.generate_custom_voice(
                text=text,
                speaker=_qwen_speaker(self.voice),
                language="English",
                instruct="Speak naturally, in a warm and clear voice.",
                stream=True,
                streaming_interval=STREAM_INTERVAL,
            )
        except Exception:
            return
        try:
            for result in results:
                piece = _audio_piece(result)
                if piece is not None:
                    yield piece
                if self._stop.is_set():
                    break
        except Exception:
            return

    def _qwen_voice(self, text: str):
        if not _qwen_machine():
            return None
        chunks: list[np.ndarray] = []
        rate = 24000
        for samples, found in self._qwen_pieces(text):
            chunks.append(samples)
            rate = found
        if not chunks:
            return None
        return np.concatenate(chunks), rate

    def _load_qwen(self):
        if self._qwen is not None:
            return self._qwen
        from mlx_audio.tts.utils import load_model

        self._qwen = load_model(MAC_VOICE_MODEL)
        return self._qwen

    def _kokoro_voice(self, text: str):
        try:
            engine = self._load_kokoro()
        except Exception:
            return None
        if engine is None:
            return None
        voice = self.voice if self.voice.startswith(("af_", "bf_")) else "af_bella"
        try:
            audio, rate = engine.create(text, voice=voice, speed=1.0, lang="en-us")
        except TypeError:
            audio, rate = engine.create(text, voice=voice, speed=1.0)
        return np.asarray(audio, dtype=np.float32), int(rate)

    def _load_kokoro(self):
        if self._kokoro is not None:
            return self._kokoro
        from kokoro_onnx import Kokoro

        model, voices = _kokoro_files(self.model_dir)
        if model is None or voices is None:
            return None
        self._kokoro = Kokoro(str(model), str(voices))
        return self._kokoro

    def _play(self, samples: np.ndarray, rate: int) -> None:
        try:
            import sounddevice as sd
        except Exception:
            return
        with sd.OutputStream(samplerate=rate, channels=1, dtype="float32", latency="low") as stream:
            self._write(stream, samples, rate)
            self._push_tail(stream, rate)

    def _play_pieces(self, pieces: queue.Queue) -> bool:
        try:
            import sounddevice as sd
        except Exception:
            while pieces.get() is not None:
                pass
            return False
        played = False
        stream = None
        rate = None
        try:
            while True:
                item = pieces.get()
                if item is None:
                    break
                samples, sample_rate = item
                if self._stop.is_set():
                    continue
                if stream is None or sample_rate != rate:
                    if stream is not None:
                        stream.stop()
                        stream.close()
                    rate = sample_rate
                    stream = sd.OutputStream(samplerate=rate, channels=1, dtype="float32", latency="low")
                    stream.start()
                self._write(stream, samples, rate)
                played = True
        finally:
            if stream is not None:
                if rate and not self._stop.is_set():
                    self._push_tail(stream, rate)
                stream.stop()
                stream.close()
        return played

    def _push_tail(self, stream, rate: int) -> None:
        """Write silence long enough for the last word to leave the speakers."""
        if self._stop.is_set() or rate <= 0:
            return
        latency = 0.0
        try:
            reported = stream.latency
            if isinstance(reported, (tuple, list)):
                reported = reported[-1]
            latency = max(0.0, float(reported or 0.0))
        except Exception:
            latency = 0.0
        seconds = max(_TAIL, latency + 0.2)
        pad = np.zeros((max(1, int(rate * seconds)), 1), dtype=np.float32)
        try:
            stream.write(pad)
        except Exception:
            return

    def _write(self, stream, samples: np.ndarray, rate: int) -> None:
        block = max(1, int(rate * 0.1))
        index = 0
        flat = np.asarray(samples, dtype=np.float32).reshape(-1)
        while index < len(flat):
            if self._stop.is_set():
                break
            stream.write(flat[index : index + block].reshape(-1, 1))
            index += block

    def _fallback(self, text: str) -> None:
        if self._stop.is_set():
            return
        if sys.platform == "darwin" and shutil.which("say"):
            self._process = subprocess.Popen(["say", "-v", "Samantha", text])
        elif sys.platform == "win32":
            script = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                "$s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Female); "
                f"$s.Speak({json.dumps(text)})"
            )
            self._process = subprocess.Popen(["powershell", "-NoProfile", "-Command", script])
        else:
            self._process = None
            return
        while self._process is not None and self._process.poll() is None:
            if self._stop.is_set():
                self._process.terminate()
                break
            try:
                self._process.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                continue


def _qwen_machine() -> bool:
    return sys.platform == "darwin" and platform.machine().lower() in {"arm64", "aarch64"}


def _audio_piece(result) -> tuple[np.ndarray, int] | None:
    audio = getattr(result, "audio", None)
    if audio is None:
        return None
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    if samples.size == 0:
        return None
    found = getattr(result, "sample_rate", None)
    rate = found if isinstance(found, int) and found > 0 else 24000
    return samples, rate


def _qwen_speaker(name: str) -> str:
    token = name.strip().lower().replace(" ", "_")
    return _QWEN_VOICES.get(token, "Serena")


def _kokoro_files(model_dir: Path) -> tuple[Path | None, Path | None]:
    candidates = [
        model_dir,
        Path.home() / ".cache" / "kokoro",
        Path("models"),
    ]
    model = None
    voices = None
    for folder in candidates:
        if (folder / "kokoro-v1.0.onnx").exists():
            model = folder / "kokoro-v1.0.onnx"
        if (folder / "voices-v1.0.bin").exists():
            voices = folder / "voices-v1.0.bin"
    return model, voices
