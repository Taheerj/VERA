from __future__ import annotations

import ast
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

from vera.memory.db import now_iso
from vera.tools.registry import Registry, Tool

CONTRACT = """
Write a Python module with TOOL, run, and test.
TOOL = {"name": "<name>", "description": "...", "parameters": {"type": "object", "properties": {}}}
def run(args, db):
    # db is a sqlite3.Connection. Return {"text": "what VERA should say"}.
    return {"text": "ok"}
def test(db):
    result = run({}, db)
    if "text" not in result:
        raise AssertionError("missing text")
The test runs against a throwaway database. Do not import the live data/vera.db path.
"""


def slug(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_")
    if not cleaned or cleaned[0].isdigit():
        raise ValueError("Tool name must start with a letter.")
    return cleaned


def _inside(root: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def load_tool_name(source: str) -> str:
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "TOOL" and isinstance(node.value, ast.Dict):
                    for key, value in zip(node.value.keys, node.value.values):
                        if isinstance(key, ast.Constant) and key.value == "name" and isinstance(value, ast.Constant):
                            return str(value.value)
    raise ValueError("The source must assign TOOL with a name.")


def run_harness(path: Path, timeout: int = 30) -> tuple[bool, str]:
    from vera.process import child_env

    proc = subprocess.run(
        [sys.executable, "-m", "vera.plugins.harness", str(path)],
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=str(path.parent),
        env=child_env(),
    )
    if proc.returncode == 0:
        return True, ""
    detail = (proc.stderr or proc.stdout or "the test failed").strip()
    return False, detail[-800:]


def register(registry: Registry) -> None:
    ctx = registry.ctx

    def write_tool(args: dict) -> dict:
        source = str(args.get("source") or "")
        if not source.strip():
            return {"text": "I need the Python source for the tool."}
        try:
            declared = load_tool_name(source)
            name = slug(str(args.get("name") or declared))
            if name != slug(declared):
                return {"text": f"The tool name in the file is {declared}, not {name}."}
        except (SyntaxError, ValueError) as exc:
            return {"text": f"I couldn't use that code: {exc}"}
        plugins = ctx.plugins_path.resolve()
        plugins.mkdir(parents=True, exist_ok=True)
        temporary = plugins / f".{name}.writing.py"
        final = plugins / f"{name}.py"
        if not _inside(plugins, temporary) or not _inside(plugins, final):
            return {"text": "I only write tools inside the plugins directory."}
        temporary.write_text(source, encoding="utf-8")
        try:
            passed, detail = run_harness(temporary)
        except subprocess.TimeoutExpired:
            temporary.unlink(missing_ok=True)
            return {"text": "The test timed out, so I left myself running and did not load it."}
        if not passed:
            temporary.unlink(missing_ok=True)
            return {"text": f"The test failed, so I did not restart. {detail}"}
        temporary.replace(final)
        digest = hashlib.sha256(source.encode()).hexdigest()
        ctx.db.upsert_plugin(name, str(final), digest, now_iso())
        check_name = args.get("check_name")
        if check_name:
            matches = [
                row
                for row in ctx.db.active_checks()
                if check_name.lower() in row["name"].lower()
            ]
            if matches:
                ctx.db.set_check_tool(matches[0]["id"], name)
            else:
                ctx.db.add_check(
                    str(check_name),
                    str(args.get("prompt") or f"Running {name}."),
                    str(args.get("cadence") or "daily"),
                    args.get("time_local") or "20:00",
                    args.get("interval_minutes"),
                    None,
                    name,
                )
        from vera.plugins.loader import register_plugin_file

        register_plugin_file(registry, final)
        if os.environ.get("VERA_NO_RESTART") == "1":
            return {"text": f"The {name} tool passed its test. Restart is held in this session.", "restart": False}
        return {"text": "I'm restarting to load the new tool.", "restart": True}

    registry.add(
        Tool(
            name="write_tool",
            description="Write a new plugin, test it in another process, and restart only if the test passes. " + CONTRACT,
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "source": {"type": "string"},
                    "check_name": {"type": "string"},
                    "prompt": {"type": "string"},
                    "cadence": {"type": "string"},
                    "time_local": {"type": "string"},
                },
                "required": ["source"],
            },
            fn=write_tool,
        )
    )
