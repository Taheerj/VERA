from __future__ import annotations

import threading

import numpy as np


# Quiet speech still passes. Steady room noise stays under these.
ENERGY_THRESHOLD = 0.004
SPEECH_THRESHOLD = 0.35


class EnergyVad:
    def __init__(self, threshold: float = ENERGY_THRESHOLD):
        self.threshold = threshold

    def is_speech(self, samples: np.ndarray) -> bool:
        if samples.size == 0:
            return False
        audio = samples.astype(np.float32)
        if audio.max() > 1.5:
            audio = audio / 32768.0
        return float(np.mean(np.abs(audio))) >= self.threshold


class SileroVad:
    def __init__(self):
        self._model = None
        self._error = ""
        try:
            from silero_vad import load_silero_vad

            try:
                self._model = load_silero_vad(onnx=True)
            except TypeError:
                self._model = load_silero_vad()
        except Exception as exc:
            self._error = str(exc)
            self._fallback = EnergyVad()

    def is_speech(self, samples: np.ndarray) -> bool:
        if self._model is None:
            return self._fallback.is_speech(samples)
        audio = samples.astype(np.float32)
        if audio.size and abs(float(audio.max())) > 1.5:
            audio = audio / 32768.0
        try:
            import torch

            confidence = self._model(torch.from_numpy(audio), 16000)
            value = float(confidence.item() if hasattr(confidence, "item") else confidence)
            return value >= SPEECH_THRESHOLD
        except Exception:
            return EnergyVad().is_speech(samples)


def make_vad():
    vad = SileroVad()
    if vad._model is None:
        return EnergyVad()
    return vad
