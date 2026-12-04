from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path


def child_env() -> dict[str, str]:
    import vera

    env = os.environ.copy()
    src = str(Path(vera.__file__).resolve().parent.parent)
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
    # Xet starts a new copy of the weights on every launch and was stalling with no bytes written.
    env["HF_HUB_DISABLE_XET"] = "1"
    return env


def pid_path(root: Path) -> Path:
    return root / "data" / "vera.pid"


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def acquire_pid(root: Path) -> None:
    path = pid_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            old = int(path.read_text().strip())
        except ValueError:
            old = 0
        if old and old != os.getpid() and _alive(old):
            raise SystemExit("VERA is already running.")
    path.write_text(str(os.getpid()))


def release_pid(root: Path) -> None:
    path = pid_path(root)
    if not path.exists():
        return
    try:
        current = int(path.read_text().strip())
    except ValueError:
        current = 0
    if current in {0, os.getpid()}:
        path.unlink(missing_ok=True)


def restart_process(root: Path) -> None:
    if os.environ.get("VERA_NO_RESTART") == "1":
        return
    release_pid(root)
    subprocess.Popen(
        [sys.executable, "-m", "vera"],
        cwd=str(root),
        env=child_env(),
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    os._exit(0)


def install_signal_cleanup(root: Path) -> None:
    def cleanup(signum, frame) -> None:
        release_pid(root)
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, cleanup)
    signal.signal(signal.SIGINT, cleanup)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, cleanup)
