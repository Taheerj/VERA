import pytest

from vera.memory.db import Database
from vera.memory.embed import HashEmbedder
from vera.tools.build import build_registry
from vera.tools.registry import ToolContext


@pytest.fixture
def embedder():
    return HashEmbedder()


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "data" / "vera.db")
    database.seed_foods()
    yield database
    database.close()


@pytest.fixture
def registry(db, embedder, tmp_path):
    plugins = tmp_path / "plugins"
    plugins.mkdir()
    return build_registry(ToolContext(db, embedder, tmp_path, plugins))
