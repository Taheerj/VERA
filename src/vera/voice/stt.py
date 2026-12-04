from __future__ import annotations

import platform
import re
import sys

import numpy as np

# A peak below this is room noise. Leave real speech near its own level.
_SPEECH_PEAK = 0.01
_TARGET_PEAK = 0.3
_MAX_GAIN = 8.0
_MAC_MODEL = "mlx-community/whisper-large-v3-turbo"
_MAC_FALLBACK = "mlx-community/whisper-small-mlx"


class Transcriber:
    def transcribe(self, samples: np.ndarray, sample_rate: int = 16000) -> str:
        if sys.platform == "darwin" and platform.machine().lower() in {"arm64", "aarch64"}:
            return self._mlx(samples, sample_rate)
        return self._faster(samples, sample_rate)

    def _mlx(self, samples: np.ndarray, sample_rate: int) -> str:
        try:
            import mlx_whisper

            audio = _waveform(samples, sample_rate)
            if audio.size == 0 or not _sounds_like_speech(audio):
                return ""
            last_error = None
            for repo in (_MAC_MODEL, _MAC_FALLBACK):
                try:
                    result = mlx_whisper.transcribe(
                        audio,
                        path_or_hf_repo=repo,
                        language="en",
                        verbose=None,
                        temperature=0.0,
                        condition_on_previous_text=False,
                        compression_ratio_threshold=2.4,
                        logprob_threshold=None,
                    )
                except Exception as exc:
                    last_error = exc
                    continue
                return _heard(result)
            if last_error is not None:
                raise last_error
            return ""
        finally:
            _release_ear()

    def warm(self) -> None:
        """Load the ear once, so the first real sentence is not spent fetching it."""
        if not (sys.platform == "darwin" and platform.machine().lower() in {"arm64", "aarch64"}):
            return
        tone = np.zeros(16000, dtype=np.float32)
        tone[2000:5000] = np.sin(np.linspace(0, 80, 3000, dtype=np.float32)) * 0.2
        tone[8000:12000] = np.sin(np.linspace(0, 120, 4000, dtype=np.float32)) * 0.25
        self._mlx(tone, 16000)

    def _faster(self, samples: np.ndarray, sample_rate: int) -> str:
        from faster_whisper import WhisperModel

        model = getattr(self, "_faster_model", None)
        if model is None:
            device = "cuda" if _cuda_available() else "cpu"
            model = WhisperModel("small", device=device, compute_type="int8")
            self._faster_model = model
        audio = _waveform(samples, sample_rate)
        if audio.size == 0 or not _sounds_like_speech(audio):
            return ""
        segments, _info = model.transcribe(audio, language="en", condition_on_previous_text=False)
        return _heard(
            {
                "text": " ".join(segment.text.strip() for segment in segments),
                "segments": [
                    {
                        "text": segment.text,
                        "no_speech_prob": getattr(segment, "no_speech_prob", 0),
                        "avg_logprob": getattr(segment, "avg_logprob", 0),
                    }
                    for segment in segments
                ],
            }
        )


def _release_ear() -> None:
    """Drop the speech model so the reply is not waiting on a full memory."""
    try:
        from mlx_whisper import transcribe as whisper_transcribe
    except Exception:
        return
    holder = getattr(whisper_transcribe, "ModelHolder", None)
    if holder is None or getattr(holder, "model", None) is None:
        return
    holder.model = None
    holder.model_path = None
    try:
        import mlx.core as mx

        mx.clear_cache()
    except Exception:
        return


def _cuda_available() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def _waveform(samples: np.ndarray, sample_rate: int) -> np.ndarray:
    """16 kHz float audio in the range Whisper expects. No external decoder."""
    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    if audio.size and float(np.max(np.abs(audio))) > 1.5:
        audio = audio / 32768.0
    audio = _resample(audio, sample_rate)
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak < _SPEECH_PEAK:
        return np.zeros(0, dtype=np.float32)
    if peak < _TARGET_PEAK:
        audio = audio * min(_MAX_GAIN, _TARGET_PEAK / peak)
    audio = np.clip(audio, -1.0, 1.0)
    return np.ascontiguousarray(_trim(audio))


def _resample(audio: np.ndarray, sample_rate: int) -> np.ndarray:
    if sample_rate == 16000 or audio.size == 0:
        return audio
    try:
        from math import gcd

        from scipy.signal import resample_poly

        divisor = gcd(int(sample_rate), 16000)
        converted = resample_poly(audio, 16000 // divisor, int(sample_rate) // divisor)
        return np.asarray(converted, dtype=np.float32)
    except Exception:
        target = max(1, int(round(audio.size * 16000 / sample_rate)))
        return np.interp(np.linspace(0, audio.size - 1, target), np.arange(audio.size), audio).astype(np.float32)


def _trim(audio: np.ndarray) -> np.ndarray:
    """Keep the speech, plus a short margin, so the quiet ends do not become words."""
    frame = 320
    pad = 1600
    if audio.size <= frame:
        return audio
    loud = [
        index
        for index in range(0, audio.size, frame)
        if float(np.mean(np.abs(audio[index : index + frame]))) >= 0.01
    ]
    if not loud:
        return audio
    start = max(0, loud[0] - pad)
    end = min(audio.size, loud[-1] + frame + pad)
    return audio[start:end]


def _sounds_like_speech(audio: np.ndarray) -> bool:
    """Steady noise has a flat level. Speech rises and falls."""
    frame = 320
    if audio.size < 16000 // 2:
        return False
    levels = np.array(
        [
            float(np.sqrt(np.mean(audio[index : index + frame] ** 2)))
            for index in range(0, audio.size - frame + 1, frame)
        ]
    )
    if levels.size < 8:
        return False
    quiet, loud = (float(value) for value in np.percentile(levels, [10, 90]))
    return loud >= 0.02 and (loud - quiet) >= 0.02 and (loud - quiet) / (loud + 1e-6) >= 0.2


def _heard(result: dict) -> str:
    segments = result.get("segments")
    if isinstance(segments, list) and segments:
        parts = []
        for segment in segments:
            if float(segment.get("no_speech_prob") or 0) >= 0.4:
                continue
            if float(segment.get("avg_logprob") or 0) < -1.0:
                continue
            parts.append(str(segment.get("text") or ""))
        if not parts:
            return ""
        text = " ".join(parts)
    else:
        text = str(result.get("text") or "")
    return _without_hallucination(text)


def _without_hallucination(text: str) -> str:
    """Drop the loop Whisper writes when it was given noise: one word, or one sentence, over and over."""
    cleaned = " ".join(text.split())
    words = re.findall(r"[a-z0-9']+", cleaned.lower())
    if _looped(words):
        return ""
    return cleaned


def _looped(words: list[str]) -> bool:
    count = len(words)
    if count >= 4:
        most = max(words.count(word) for word in set(words))
        if most / count >= 0.8:
            return True
    if count < 6:
        return False
    for size in range(2, count // 2 + 1):
        for start in range(0, count - size * 2 + 1):
            phrase = words[start : start + size]
            copies = 1
            index = start + size
            while index + size <= count and words[index : index + size] == phrase:
                copies += 1
                index += size
            if copies < 2:
                continue
            if size >= 3 or copies >= 3:
                if copies * size / count >= 0.7:
                    return True
    return False
