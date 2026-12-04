from __future__ import annotations

import sys
from pathlib import Path


def install(root: Path, python: str | None = None) -> str:
    python = python or sys.executable
    if sys.platform == "darwin":
        return _install_mac(root, python)
    if sys.platform == "win32":
        return _install_windows(root, python)
    raise SystemExit("Login install is implemented for macOS and Windows.")


def uninstall() -> str:
    if sys.platform == "darwin":
        path = Path.home() / "Library" / "LaunchAgents" / "com.vera.life.plist"
        if path.exists():
            path.unlink()
        return f"Removed {path}"
    if sys.platform == "win32":
        path = _windows_startup() / "VERA.cmd"
        if path.exists():
            path.unlink()
        return f"Removed {path}"
    raise SystemExit("Login install is implemented for macOS and Windows.")


def _install_mac(root: Path, python: str) -> str:
    agents = Path.home() / "Library" / "LaunchAgents"
    agents.mkdir(parents=True, exist_ok=True)
    path = agents / "com.vera.life.plist"
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.vera.life</string>
    <key>ProgramArguments</key>
    <array>
        <string>{python}</string>
        <string>-m</string>
        <string>vera</string>
    </array>
    <key>WorkingDirectory</key>
    <string>{root}</string>
    <key>RunAtLoad</key>
    <true/>
    <key>EnvironmentVariables</key>
    <dict>
        <key>VERA_ROOT</key>
        <string>{root}</string>
    </dict>
</dict>
</plist>
""",
        encoding="utf-8",
    )
    return f"Wrote {path}. Log out and back in, or load the agent, to start VERA at login."


def _windows_startup() -> Path:
    appdata = Path.home() / "AppData" / "Roaming"
    return appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def _install_windows(root: Path, python: str) -> str:
    folder = _windows_startup()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "VERA.cmd"
    path.write_text(f'@echo off\r\ncd /d "{root}"\r\nset VERA_ROOT={root}\r\n"{python}" -m vera\r\n', encoding="utf-8")
    return f"Wrote {path}"
