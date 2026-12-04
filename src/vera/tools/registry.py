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

    def catalog(self) -> str:
        lines = []
        for tool in self.tools.values():
            lines.append(f"- {tool.name}: {tool.description}")
        return "\n".join(lines)
