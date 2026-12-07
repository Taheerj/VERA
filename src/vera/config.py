from __future__ import annotations

import os
import platform
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from vera.paths import plugins_dir, project_root

# Huihui's abliterated Qwen3.5 4B at 4-bit is the brain on a 16 GB Mac.
STRATA_MODEL = "SQ-10"
MAC_MODEL = "interimlabs/InterimLabs-Huihui-Qwen3.5-4B-abliterated-MLX-4bit"
MAC_FALLBACK = None
# Compact fits a 16 GB card. The label is the name Strata serves after setup.
WINDOWS_MODEL = "qwen4-abliterated"
WINDOWS_REPO = "SC117/Qwen4-35B-A3B-abliterated-Strata"


@dataclass(frozen=True)
class Profile:
    name: str
    runtime: str
    model: str
    context_tokens: int
    fallback_model: str | None = None
    n_gpu_layers: int = -1
    model_repo: str | None = None


@dataclass(frozen=True)
class Config:
    root: Path
    profile: Profile
    wake_phrase: str = "hey vera"
    voice: str = "Ono_Anna"
    voice_alt: str = "Ryan"
    hotkey: str = "<ctrl>+<shift>+<space>"
    db_path: Path = Path("data/vera.db")
    plugins_path: Path = Path("plugins")

    @property
    def input_budget(self) -> int:
        return max(256, int(self.profile.context_tokens * 0.75))

    @property
    def reply_tokens(self) -> int:
        # A spoken reply is a sentence or two. A long cap makes her sit in silence.
        return 160


def _runtime_override(profile: Profile) -> Profile:
    """VERA_RUNTIME=strata uses a Strata server instead of loading a model in VERA."""
    chosen = os.environ.get("VERA_RUNTIME", "").strip().lower()
    if chosen != "strata":
        return profile
    model = os.environ.get("VERA_STRATA_MODEL", "").strip()
    if not model and profile.runtime == "strata":
        model = profile.model
    return Profile(
        name=profile.name,
        runtime="strata",
        model=model or STRATA_MODEL,
        context_tokens=min(profile.context_tokens, 8192),
        fallback_model=None,
        n_gpu_layers=profile.n_gpu_layers,
        model_repo=profile.model_repo,
    )


def detect_profile_name() -> str:
    chosen = os.environ.get("VERA_PROFILE", "").strip().lower()
    if chosen in {"mac", "windows"}:
        return chosen
    if sys.platform == "darwin" and platform.machine().lower() in {"arm64", "aarch64"}:
        return "mac"
    return "windows"


def default_profile(name: str, root: Path) -> Profile:
    if name == "mac":
        return Profile(
            name="mac",
            runtime="mlx",
            model=MAC_MODEL,
            context_tokens=8192,
            fallback_model=MAC_FALLBACK,
            model_repo=MAC_MODEL,
        )
    return Profile(
        name="windows",
        runtime="strata",
        model=WINDOWS_MODEL,
        context_tokens=16384,
        fallback_model=None,
        model_repo=WINDOWS_REPO,
    )


def load_config(root: Path | None = None) -> Config:
    root = (root or project_root()).resolve()
    name = detect_profile_name()
    profile = default_profile(name, root)
    wake = "hey vera"
    voice = "Ono_Anna"
    voice_alt = "Ryan"
    hotkey = "<ctrl>+<shift>+<space>"
    path = root / "config.toml"
    if path.exists():
        with path.open("rb") as handle:
            raw = tomllib.load(handle)
        voice_raw = raw.get("voice", {})
        wake = str(voice_raw.get("wake_phrase", wake))
        voice = str(voice_raw.get("kokoro_voice", voice))
        voice_alt = str(voice_raw.get("kokoro_voice_alt", voice_alt))
        hotkey = str(voice_raw.get("hotkey", hotkey))
        chosen = raw.get("profile", {}).get(name, {})
        if chosen:
            profile = Profile(
                name=name,
                runtime=str(chosen.get("runtime", profile.runtime)),
                model=str(chosen.get("model", profile.model)),
                context_tokens=int(chosen.get("context_tokens", profile.context_tokens)),
                fallback_model=chosen.get("fallback_model", profile.fallback_model),
                n_gpu_layers=int(chosen.get("n_gpu_layers", profile.n_gpu_layers)),
                model_repo=chosen.get("model_repo", profile.model_repo),
            )
    profile = _runtime_override(profile)
    db_path = root / "data" / "vera.db"
    return Config(
        root=root,
        profile=profile,
        wake_phrase=wake.lower(),
        voice=voice,
        voice_alt=voice_alt,
        hotkey=hotkey,
        db_path=db_path,
        plugins_path=plugins_dir(root),
    )
