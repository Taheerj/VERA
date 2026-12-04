from __future__ import annotations

import json
import re
import threading
import uuid
import wave
from datetime import datetime
from pathlib import Path

import numpy as np

KEEP = 10
_ID = re.compile(r"^[0-9a-f]{12}$")


def _write_wav(path: Path, samples: np.ndarray, rate: int) -> None:
    pcm = np.clip(samples, -1.0, 1.0)
    frames = (pcm * 32767.0).astype(np.int16).tobytes()
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(frames)


class SpeechClips:
    """The newest spoken replies, kept as wav files beside the database."""

    def __init__(self, folder: Path, keep: int = KEEP):
        self.folder = Path(folder)
        self.keep = keep
        self._lock = threading.Lock()

    def save(self, samples, rate: int, text: str) -> dict | None:
        audio = np.asarray(samples, dtype=np.float32).reshape(-1)
        cleaned = " ".join(str(text).split())
        if audio.size == 0 or rate <= 0 or not cleaned:
            return None
        stamp = datetime.now().astimezone()
        record = {
            "id": uuid.uuid4().hex[:12],
            "text": cleaned,
            "time": stamp.strftime("%H:%M:%S"),
        }
        with self._lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            _write_wav(self.folder / f"{record['id']}.wav", audio, int(rate))
            rows = [record, *self._read()]
            dropped = rows[self.keep :]
            rows = rows[: self.keep]
            self._write_index(rows)
            for old in dropped:
                self._remove(str(old.get("id", "")))
        return record

    def list(self) -> list[dict]:
        with self._lock:
            rows = [row for row in self._read() if self._path(str(row.get("id", ""))).is_file()]
            rows = rows[: self.keep]
            return rows

    def file(self, clip_id: str) -> Path | None:
        if not _ID.fullmatch(clip_id or ""):
            return None
        path = self.folder / f"{clip_id}.wav"
        if path.is_file():
            return path
        return None

    def _read(self) -> list[dict]:
        path = self.folder / "index.json"
        if not path.is_file():
            return []
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(rows, list):
            return []
        kept = []
        for row in rows:
            if isinstance(row, dict) and _ID.fullmatch(str(row.get("id", ""))):
                kept.append({"id": row["id"], "text": str(row.get("text") or ""), "time": str(row.get("time") or "")})
        return kept

    def _write_index(self, rows: list[dict]) -> None:
        target = self.folder / "index.json"
        temporary = self.folder / "index.json.tmp"
        temporary.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        temporary.replace(target)

    def _path(self, clip_id: str) -> Path:
        if not _ID.fullmatch(clip_id):
            return self.folder / ".invalid"
        return self.folder / f"{clip_id}.wav"

    def _remove(self, clip_id: str) -> None:
        path = self._path(clip_id)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            return
