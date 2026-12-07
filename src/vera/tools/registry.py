from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from vera.memory.db import Database


@dataclass
class ToolContext:
    db: Database
    embedder: object
    root: Path
    plugins_path: Path


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    fn: Callable[[dict], dict]
    plugin_path: Path | None = None


class Registry:
    def __init__(self, ctx: ToolContext):
        self.ctx = ctx
        self.tools: dict[str, Tool] = {}

    def add(self, tool: Tool) -> None:
        self.tools[tool.name] = tool

    def call(self, name: str, arguments: dict | None) -> dict:
        tool = self.tools.get(name)
        if tool is None:
            return {"text": f"I don't have a tool named {name}."}
        args = arguments if isinstance(arguments, dict) else {}
        try:
            if tool.plugin_path is not None:
                from vera.plugins.runner import run_plugin

                return run_plugin(tool.plugin_path, args, self.ctx.db.path)
            return tool.fn(args)
        except Exception as exc:
            return {"text": f"{name} failed: {exc}"}

    def catalog(self, arguments: bool = False) -> str:
        lines = []
        for tool in self.tools.values():
            line = f"- {tool.name}: {tool.description}"
            if arguments:
                props = tool.parameters.get("properties") if isinstance(tool.parameters, dict) else None
                required = tool.parameters.get("required") if isinstance(tool.parameters, dict) else None
                names = []
                for key in props or {}:
                    names.append(key if key in (required or []) else f"{key}?")
                if names:
                    line += " Arguments: " + ", ".join(names) + "."
            lines.append(line)
        return "\n".join(lines)
