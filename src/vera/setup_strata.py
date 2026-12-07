"""Install Strata and start the model for this computer.

On a Mac that is Inkling SQ-10. On Windows and Linux it is Qwen4-35B-A3B
Compact, abliterated, which fits a 16 GB graphics card.

    python -m vera.setup_strata
    python -m vera.setup_strata --plan
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from vera.config import load_config

FEED = "https://github.com/Niko1221/Strata/releases/latest/download"
REPO = "SC117/Qwen4-35B-A3B-abliterated-Strata"
FAMILY = "qwen4-35b-a3b"
LABEL = "qwen4-abliterated"
PACK_NAME = "Qwen4-35B-A3B-Compact-abliterated.strata"
# Compact is the 16 GB pack. PLE-Q8 stays in system RAM on a 64 GB machine.
PACK_FILES = (
    (PACK_NAME, 11_489_329_152),
    ("Qwen4-35B-A3B-PLE-Q8_0.gguf", 21_760_423_792),
    ("Qwen4-35B-A3B-MTP.strata", 375_226_368),
    ("tokenizer/chat_template.jinja", 11_897),
    ("tokenizer/generation_config.json", 201),
    ("tokenizer/tiktoken.model", 4_827_458),
    ("tokenizer/tokenizer.json", 13_305_274),
    ("tokenizer/tokenizer_config.json", 8_645),
)


def installer_name(platform: str) -> str:
    if platform == "win32":
        return "install.ps1"
    if platform in {"darwin", "linux"}:
        return "install.sh"
    raise SystemExit("This setup is for macOS, Windows, and Linux.")


def strata_candidates(platform: str, home: Path, localappdata: str = "") -> list[Path]:
    if platform == "win32":
        root = Path(localappdata) if localappdata else home / "AppData" / "Local"
        return [root / "Strata" / "terminal" / "current" / "bin" / "strata.cmd"]
    shared = home / ".local" / "share" / "strata" / "terminal" / "current" / "bin" / "strata"
    return [home / ".local" / "bin" / "strata", shared]


def find_strata(platform: str | None = None) -> Path | None:
    platform = platform or sys.platform
    found = shutil.which("strata")
    if found:
        return Path(found)
    home = Path.home()
    local = os.environ.get("LOCALAPPDATA", "")
    for path in strata_candidates(platform, home, local):
        if path.is_file():
            return path
    return None


def pack_dir(root: Path) -> Path:
    return root / "models" / "qwen4-abliterated"


def pending_files(folder: Path, files: tuple[tuple[str, int], ...] = PACK_FILES) -> list[tuple[str, int]]:
    missing = []
    for name, size in files:
        path = folder / name
        if not path.is_file() or path.stat().st_size != size:
            missing.append((name, size))
    return missing


def launch_command(
    binary: Path,
    *,
    plan: bool = False,
    platform: str | None = None,
    model_path: Path | None = None,
) -> list[str]:
    platform = platform or sys.platform
    if platform == "darwin":
        command = [
            str(binary),
            "launch",
            "--family",
            "inkling-2-mini",
            "--model",
            "SQ-10",
            "--vision",
            "off",
            "--thinking",
            "off",
            "--context",
            "8192",
        ]
    else:
        command = [
            str(binary),
            "launch",
            "--family",
            FAMILY,
            "--model-path",
            str(model_path or pack_dir(Path(".")) / PACK_NAME),
            "--custom-label",
            LABEL,
            "--vision",
            "off",
            "--thinking",
            "off",
            "--mtp",
            "on",
            "--ple",
            "q8",
            "--kv",
            "q4_0",
            "--context",
            "16384",
        ]
    command += ["--yes", "--no-tui"]
    if plan:
        command.append("--plan")
    return command


def install_cli() -> Path:
    existing = find_strata()
    if existing is not None:
        print(f"Strata is already installed: {existing}", flush=True)
        return existing
    name = installer_name(sys.platform)
    url = f"{FEED}/{name}"
    print(f"Downloading the Strata installer from {url}", flush=True)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / name
        urllib.request.urlretrieve(url, path)
        if sys.platform == "win32":
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path)],
                check=True,
            )
        else:
            subprocess.run(["sh", str(path)], check=True)
    installed = find_strata()
    if installed is None:
        raise SystemExit("The installer finished, but the strata command was not found.")
    return installed


def ensure_pack(root: Path) -> Path:
    folder = pack_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    missing = pending_files(folder)
    if not missing:
        print(f"Qwen 4 abliterated is already in {folder}", flush=True)
        return folder / PACK_NAME
    total = sum(size for _name, size in missing)
    print(f"Downloading Qwen 4 abliterated, about {total / 1_000_000_000:.1f} GB, into {folder}", flush=True)
    for name, size in missing:
        dest = folder / name
        url = f"https://huggingface.co/{REPO}/resolve/main/{name}?download=true"
        _fetch(url, dest, size)
    return folder / PACK_NAME


def _fetch(url: str, dest: Path, total: int) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size == total:
        print(f"Already downloaded {dest.name}", flush=True)
        return
    partial = dest.parent / f"{dest.name}.partial"
    done = partial.stat().st_size if partial.exists() else 0
    if done > total:
        partial.unlink()
        done = 0
    headers = {"User-Agent": "VERA"}
    if done:
        headers["Range"] = f"bytes={done}-"
    request = urllib.request.Request(url, headers=headers)
    print(f"Downloading {dest.name}", flush=True)
    with urllib.request.urlopen(request, timeout=60) as response:
        status = int(getattr(response, "status", 200))
        if done and status != 206:
            partial.unlink(missing_ok=True)
            done = 0
        with partial.open("ab" if done else "wb") as handle:
            while True:
                chunk = response.read(8 * 1024 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
                done += len(chunk)
                if done == len(chunk) or done % (256 * 1024 * 1024) < len(chunk):
                    print(f"  {dest.name}  {done / 1_000_000_000:.1f} / {total / 1_000_000_000:.1f} GB", flush=True)
    if partial.stat().st_size != total:
        raise SystemExit(f"{dest.name} stopped at {partial.stat().st_size} of {total} bytes. Run this again to continue.")
    partial.replace(dest)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Install Strata and start VERA's model.")
    parser.add_argument("--plan", action="store_true", help="Show what would download, and do not start the model.")
    args = parser.parse_args(argv)
    binary = install_cli()
    model_path = None
    if sys.platform != "darwin":
        model_path = ensure_pack(load_config().root)
    command = launch_command(binary, plan=args.plan, model_path=model_path)
    if sys.platform == "darwin":
        detail = "Inkling SQ-10. The first run downloads about 10.5 GB."
    else:
        detail = "Qwen 4 abliterated. Voice and chat both use the server it leaves at http://127.0.0.1:8080."
    print(("Checking the plan for " if args.plan else "Starting ") + detail, flush=True)
    try:
        subprocess.run(command, check=True)
    except subprocess.CalledProcessError:
        raise SystemExit("Strata did not stay up. The download stays in place, so the next run continues from it.") from None


if __name__ == "__main__":
    main()
