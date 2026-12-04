import wave

import numpy as np

from vera.voice.clips import SpeechClips


def test_only_the_newest_ten_speeches_are_kept(tmp_path):
    clips = SpeechClips(tmp_path)
    tone = np.linspace(-0.4, 0.4, 16, dtype=np.float32)
    saved = [clips.save(tone, 24000, f"line {index}") for index in range(11)]
    rows = clips.list()
    assert len(rows) == 10
    assert rows[0]["text"] == "line 10"
    assert rows[-1]["text"] == "line 1"
    assert saved[0] is not None
    assert not (tmp_path / f"{saved[0]['id']}.wav").exists()
    newest = tmp_path / f"{rows[0]['id']}.wav"
    with wave.open(str(newest), "rb") as handle:
        assert handle.getnchannels() == 1
        assert handle.getframerate() == 24000
        assert handle.getnframes() == 16
    assert clips.file("../secret") is None
    assert clips.file(rows[0]["id"]) == newest
