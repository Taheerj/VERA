from __future__ import annotations

import queue
import threading
import time
from collections import deque

import numpy as np

from vera.activity import note
from vera.voice.gate import route_transcript
from vera.voice.stt import Transcriber
from vera.voice.vad import make_vad

# One frame is about 32 ms, whatever rate the microphone uses.
_PREROLL = 16
_HOLD = 30


def _open_input(sd, callback):
    """Record at the microphone's own rate. Forcing 16 kHz makes the words come out wrong."""
    info = sd.query_devices(kind="input")
    name = str(info.get("name") or "microphone")
    rate = int(round(float(info.get("default_samplerate") or 16000)))
    frame = max(256, int(round(rate * 0.032)))
    try:
        stream = sd.InputStream(
            samplerate=rate,
            channels=1,
            dtype="float32",
            blocksize=frame,
            callback=callback,
        )
    except Exception:
        rate = 16000
        frame = 512
        stream = sd.InputStream(
            samplerate=rate,
            channels=1,
            dtype="float32",
            blocksize=frame,
            callback=callback,
        )
    return stream, rate, name


class Listener:
    def __init__(self, wake_phrase: str, on_text, speaker, hotkey: str = "<ctrl>+<shift>+<space>", on_overheard=None):
        self.wake_phrase = wake_phrase
        self.on_text = on_text
        self.on_overheard = on_overheard or (lambda _text: None)
        self.speaker = speaker
        self._queue: queue.Queue | None = None
        self.hotkey = hotkey
        self.push_to_talk = threading.Event()
        self._vad = make_vad()
        self._transcriber = Transcriber()
        self.sample_rate = 16000

    def loop(self, stop: threading.Event) -> None:
        self._start_hotkey()
        try:
            import sounddevice as sd
        except Exception:
            note("listening  microphone library is not installed, typed messages still work")
            while not stop.is_set():
                stop.wait(1.0)
            return
        audio_queue: queue.Queue = queue.Queue()

        def callback(indata, frames, time_info, status) -> None:
            audio_queue.put(indata.copy())

        try:
            stream, capture_rate, mic_name = _open_input(sd, callback)
        except Exception as exc:
            note(f"listening  microphone is unavailable ({exc}), typed messages still work")
            while not stop.is_set():
                stop.wait(1.0)
            return
        self.capture_rate = capture_rate
        note(f"listening  {mic_name} at {capture_rate}")
        self._queue = audio_queue
        voiced = 0
        silent = 0
        heard = False
        captured: list[np.ndarray] = []
        recent: deque[np.ndarray] = deque(maxlen=_PREROLL)
        with stream:
            while not stop.is_set():
                try:
                    frame = audio_queue.get(timeout=0.2).reshape(-1)
                except queue.Empty:
                    continue
                if self.speaker is not None and self.speaker.speaking():
                    captured = []
                    recent.clear()
                    voiced = 0
                    silent = 0
                    heard = False
                    self._drain(audio_queue)
                    continue
                speech = self._vad.is_speech(frame)
                if speech:
                    if not heard:
                        note("hearing  someone is speaking")
                        heard = True
                        captured.extend(recent)
                        recent.clear()
                    voiced += 1
                    silent = 0
                    captured.append(frame)
                elif captured:
                    silent += 1
                    captured.append(frame)
                    if silent > _HOLD and voiced > 5:
                        samples = np.concatenate(captured)
                        limit = int(getattr(self, "capture_rate", self.sample_rate) * 12)
                        if samples.size > limit:
                            samples = samples[-limit:]
                        captured = []
                        voiced = 0
                        silent = 0
                        heard = False
                        self._handle(samples)
                else:
                    recent.append(frame)
                    voiced = 0
                    heard = False

    def _handle(self, samples: np.ndarray) -> None:
        note("transcribing")
        try:
            text = self._transcriber.transcribe(samples, getattr(self, "capture_rate", self.sample_rate))
        except Exception as exc:
            note(f"transcribing  failed ({exc})")
            return
        heard = " ".join(text.split())
        note(f"transcribing  {heard or '(no words)'}")
        forced = self.push_to_talk.is_set()
        self.push_to_talk.clear()
        kind, payload = route_transcript(text, self.wake_phrase, forced)
        if kind == "address":
            note(f"heard  {payload}")
            self.on_text(payload, True)
            self._settle()
            return
        if kind == "overhear":
            self.on_overheard(payload)
            self._settle()
            note("listening  still listening")
            return
        note("listening  still listening")

    def _settle(self) -> None:
        """Drop the audio captured while she was speaking, so she does not answer herself."""
        if self._queue is None:
            return
        self._drain(self._queue)
        time.sleep(0.25)
        self._drain(self._queue)

    def _drain(self, audio_queue: queue.Queue) -> None:
        while True:
            try:
                audio_queue.get_nowait()
            except queue.Empty:
                return

    def _start_hotkey(self) -> None:
        try:
            from pynput import keyboard

            listener = keyboard.GlobalHotKeys({self.hotkey: lambda: self.push_to_talk.set()})
            listener.daemon = True
            listener.start()
        except Exception:
            return
