"""Wipe VERA's memory and leave a fresh database.

    python -m vera.reset
    python -m vera.reset --yes
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

from vera.config import load_config
from vera.memory.db import Database
from vera.process import pid_path


def database_files(path: Path) -> list[Path]:
    text = str(path)
    return [Path(text + suffix) for suffix in ("", "-wal", "-shm", "-journal")]


def vera_running(root: Path) -> bool:
    path = pid_path(root)
    if not path.exists():
        return False
    try:
        pid = int(path.read_text().strip())
    except ValueError:
        return False
    if not pid or pid == os.getpid():
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def database_is_busy(path: Path) -> bool:
    if not path.exists():
        return False
    conn = sqlite3.connect(path, timeout=0.2)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.rollback()
        return False
    except sqlite3.OperationalError:
        return True
    finally:
        conn.close()


def database_is_open(path: Path) -> bool:
    if not path.exists():
        return False
    lsof = shutil.which("lsof")
    if lsof is None:
        return False
    proc = subprocess.run([lsof, "-t", str(path)], capture_output=True, text=True)
    for line in proc.stdout.split():
        if line.strip().isdigit() and int(line) != os.getpid():
            return True
    return False


def blocked(root: Path, path: Path) -> str | None:
    if vera_running(root) or database_is_open(path) or database_is_busy(path):
        return "Quit voice and chat first. Both keep the database open."
    return None


def wipe(path: Path) -> list[Path]:
    """Delete the database files and create an empty one with the food table."""
    removed = []
    for file in database_files(path):
        if not file.exists():
            continue
        try:
            file.unlink()
        except OSError as exc:
            raise SystemExit(f"Quit voice and chat first. {file.name} is still open.") from exc
        removed.append(file)
    db = Database(path)
    try:
        db.seed_foods()
    finally:
        db.close()
    return removed


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Wipe VERA's memory and start from an empty database.")
    parser.add_argument("--yes", action="store_true", help="Wipe without asking.")
    args = parser.parse_args(argv)
    config = load_config()
    reason = blocked(config.root, config.db_path)
    if reason:
        raise SystemExit(reason)
    if not args.yes:
        if not sys.stdin.isatty():
            raise SystemExit("Pass --yes to wipe the database.")
        print(f"This deletes every memory in {config.db_path}.")
        typed = input("Type wipe to continue: ").strip()
        if typed != "wipe":
            raise SystemExit("Left the database as it is.")
    wipe(config.db_path)
    print(f"Memory is empty. Fresh database at {config.db_path}")


if __name__ == "__main__":
    main()
