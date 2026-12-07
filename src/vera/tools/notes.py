from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from vera.paths import data_dir
from vera.tools.registry import Registry, Tool


def note_filename(title: str, stamp: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:48]
    if not slug:
        slug = "note"
    return f"{slug}-{stamp}.md"


def write_note(root: Path, title: str, content: str, stamp: str) -> Path:
    folder = data_dir(root) / "notes"
    folder.mkdir(parents=True, exist_ok=True)
    path = (folder / note_filename(title, stamp)).resolve()
    if path.parent != folder.resolve():
        raise ValueError("That note would leave the notes folder.")
    text = content if content.endswith("\n") else content + "\n"
    path.write_text(text, encoding="utf-8")
    return path


def register(registry: Registry) -> None:
    root = registry.ctx.root

    def write_markdown(args: dict) -> dict:
        content = str(args.get("content") or "").strip()
        if not content:
            return {"text": "I need the markdown to write."}
        title = str(args.get("title") or "note")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = write_note(root, title, content, stamp)
        try:
            shown = path.relative_to(root)
        except ValueError:
            shown = path
        return {"text": f"Saved the full reply to {shown}"}

    registry.add(
        Tool(
            name="write_markdown",
            description="Save a complete markdown document on this computer, under data/notes.",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "A short file title."},
                    "content": {"type": "string", "description": "The full markdown to save."},
                },
                "required": ["content"],
            },
            fn=write_markdown,
        )
    )
