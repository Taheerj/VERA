from __future__ import annotations

import logging
import sys

from vera.app import App
from vera.config import load_config
from vera.install import install, uninstall
from vera.memory.db import Database
from vera.memory.embed import make_embedder
from vera.tools.build import build_registry
from vera.tools.registry import ToolContext
from vera.turn import handle_utterance


def main(argv: list[str] | None = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    if args[:1] == ["install"]:
        config = load_config()
        print(install(config.root))
        return
    if args[:1] == ["uninstall"]:
        print(uninstall())
        return
    if args[:1] == ["once"]:
        text = " ".join(args[1:]).strip()
        if not text:
            raise SystemExit("IDK")
        config = load_config()
        db = Database(config.db_path)
        db.seed_foods()
        embedder = make_embedder()
        registry = build_registry(ToolContext(db, embedder, config.root, config.plugins_path))
        print(handle_utterance(db, embedder, registry, text, brain=None, config=config))
        db.close()
        return
    App().run()


if __name__ == "__main__":
    main()
