import os

from vera.config import load_config
from vera.voice.gate import accepted_command


def test_wake_gate():
    from vera.voice.gate import route_transcript

    assert accepted_command("Hey Vera, log breakfast") == "log breakfast"
    assert accepted_command("hello there") is None
    assert route_transcript("Hey Vera, what time is it") == ("address", "what time is it")
    assert route_transcript("Hi Vera") == ("address", "Hi Vera")
    assert route_transcript("Hello Vera, how are you") == ("address", "how are you")
    assert route_transcript("I might cook pasta tonight") == ("overhear", "I might cook pasta tonight")
    assert route_transcript("Vera, what time is it") == ("address", "what time is it")
    assert route_transcript("Vera") == ("address", "Vera")
    assert route_transcript("I told Sam about Vera") == ("overhear", "I told Sam about Vera")


def test_profile_switch(monkeypatch, tmp_path):
    monkeypatch.setenv("VERA_ROOT", str(tmp_path))
    monkeypatch.setenv("VERA_PROFILE", "windows")
    (tmp_path / "pyproject.toml").write_text("[project]\nname='vera'\n")
    (tmp_path / "src" / "vera").mkdir(parents=True)
    windows = load_config(tmp_path)
    assert windows.profile.runtime == "strata"
    assert windows.profile.model == "qwen4-abliterated"
    assert windows.profile.model_repo == "SC117/Qwen4-35B-A3B-abliterated-Strata"
    assert windows.profile.context_tokens == 16384
    assert windows.db_path == tmp_path / "data" / "vera.db"
    monkeypatch.setenv("VERA_PROFILE", "mac")
    mac = load_config(tmp_path)
    assert mac.profile.runtime == "mlx"
    assert mac.profile.model == "interimlabs/InterimLabs-Huihui-Qwen3.5-4B-abliterated-MLX-4bit"
    assert mac.profile.fallback_model is None
    assert mac.voice == "Ono_Anna"
    assert mac.reply_tokens == 160
    assert mac.profile.context_tokens == 8192
    assert os.environ["VERA_PROFILE"] == "mac"
    monkeypatch.setenv("VERA_RUNTIME", "strata")
    monkeypatch.setenv("VERA_STRATA_MODEL", "qwen4-abliterated")
    strata = load_config(tmp_path)
    assert strata.profile.runtime == "strata"
    assert strata.profile.model == "qwen4-abliterated"
