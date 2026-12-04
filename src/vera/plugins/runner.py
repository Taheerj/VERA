from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from vera.plugins.loader import load_module, validate


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("usage: python -m vera.plugins.runner FILE [JSON]", file=sys.stderr)
        return 2
    path = Path(argv[0])
    args = json.loads(argv[1]) if len(argv) > 1 else {}
    db_path = os.environ.get("VERA_DB")
    if not db_path:
        print("VERA_DB is not set", file=sys.stderr)
        return 2
    try:
        module = load_module(path)
        validate(module)
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        result = module.run(args if isinstance(args, dict) else {}, conn)
        conn.commit()
        conn.close()
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    if not isinstance(result, dict):
        result = {"text": str(result)}
    print(json.dumps(result))
    return 0


def run_plugin(path: Path, args: dict, db_path: Path, timeout: int = 30) -> dict:
    from vera.process import child_env

    env = child_env()
    env["VERA_DB"] = str(db_path)
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "vera.plugins.runner", str(path), json.dumps(args)],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return {"text": "The tool timed out."}
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "the tool failed").strip()
        return {"text": f"The tool failed: {detail[-500:]}"}
    line = (proc.stdout or "").strip().splitlines()
    if not line:
        return {"text": "The tool returned nothing."}
    try:
        payload = json.loads(line[-1])
    except json.JSONDecodeError:
        return {"text": line[-1][:500]}
    if not isinstance(payload, dict):
        return {"text": str(payload)}
    return payload


if __name__ == "__main__":
    raise SystemExit(main())
