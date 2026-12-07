import sqlite3

from vera.memory.db import Database
from vera.reset import blocked, database_is_busy, wipe


def test_wipe_forgets_memory_and_restores_the_food_table(tmp_path):
    path = tmp_path / "data" / "vera.db"
    db = Database(path)
    db.insert_fact("Sam likes tea")
    db.insert_turn("user", "hello")
    db.create_chat("Old conversation")
    wal = tmp_path / "data" / "vera.db-wal"
    wal.write_text("leftover")
    db.close()

    removed = wipe(path)

    assert wal in removed
    assert not wal.exists()
    fresh = Database(path)
    try:
        assert list(fresh.facts()) == []
        assert list(fresh.list_chats()) == []
        assert fresh.query("SELECT COUNT(*) AS n FROM turns")[0]["n"] == 0
        assert fresh.find_food("egg") is not None
    finally:
        fresh.close()


def test_a_locked_database_is_left_alone(tmp_path):
    path = tmp_path / "data" / "vera.db"
    db = Database(path)
    db.insert_fact("keep this")
    db.close()
    holder = sqlite3.connect(path, timeout=0.2)
    holder.execute("BEGIN IMMEDIATE")
    try:
        assert database_is_busy(path)
        assert blocked(tmp_path, path) == "Quit voice and chat first. Both keep the database open."
    finally:
        holder.rollback()
        holder.close()
    still = Database(path)
    try:
        assert still.facts()[0]["text"] == "keep this"
    finally:
        still.close()
