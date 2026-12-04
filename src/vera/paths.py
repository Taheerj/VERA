from __future__ import annotations

import os
from pathlib import Path


def project_root() -> Path:
    env = os.environ.get("VERA_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    here = Path(__file__).resolve()
    for candidate in (here, *here.parents):
        if (candidate / "pyproject.toml").exists() and (candidate / "src" / "vera").exists():
            return candidate
    return Path.cwd().resolve()


def data_dir(root: Path | None = None) -> Path:
    path = (root or project_root()) / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def plugins_dir(root: Path | None = None) -> Path:
    path = (root or project_root()) / "plugins"
    path.mkdir(parents=True, exist_ok=True)
    return path
