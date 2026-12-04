from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

from vera.memory.schema import FTS, SCHEMA
from vera.plugins.loader import load_module, validate


def _throwaway() -> sqlite3.Connection:
    handle = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    handle.close()
    conn = sqlite3.connect(handle.name)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    try:
        conn.executescript(FTS)
    except sqlite3.DatabaseError:
        pass
    return conn


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("usage: python -m vera.plugins.harness FILE", file=sys.stderr)
        return 2
    path = Path(argv[0])
    try:
        module = load_module(path)
        validate(module)
        conn = _throwaway()
        try:
            module.test(conn)
            conn.commit()
        finally:
            name = conn.execute("PRAGMA database_list").fetchone()[2]
            conn.close()
            if name:
                Path(name).unlink(missing_ok=True)
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
