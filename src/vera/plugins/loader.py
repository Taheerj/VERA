from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from vera.tools.registry import Registry, Tool


def load_module(path: Path):
    spec = importlib.util.spec_from_file_location(f"vera_plugin_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate(module) -> None:
    tool = getattr(module, "TOOL", None)
    if not isinstance(tool, dict):
        raise TypeError("TOOL must be a dict.")
    for key in ("name", "description", "parameters"):
        if key not in tool:
            raise TypeError(f"TOOL is missing {key}.")
    if not callable(getattr(module, "run", None)):
        raise TypeError("run must be a function.")
    if not callable(getattr(module, "test", None)):
        raise TypeError("test must be a function.")


def register_plugin_file(registry: Registry, path: Path) -> str | None:
    try:
        module = load_module(path)
        validate(module)
    except Exception as exc:
        registry.ctx.db.disable_plugin(path.stem)
        return str(exc)
    tool = module.TOOL
    registry.add(
        Tool(
            name=str(tool["name"]),
            description=str(tool["description"]),
            parameters=tool["parameters"] if isinstance(tool["parameters"], dict) else {},
            fn=lambda args, module=module: module.run(args, registry.ctx.db.conn),
            plugin_path=path,
        )
    )
    return None


def load_enabled(registry: Registry) -> list[str]:
    problems = []
    for row in registry.ctx.db.enabled_plugins():
        path = Path(row["path"])
        if not path.exists():
            registry.ctx.db.disable_plugin(row["name"])
            problems.append(f"{row['name']} is missing from disk.")
            continue
        error = register_plugin_file(registry, path)
        if error:
            problems.append(f"{row['name']} failed to load: {error}")
    return problems
