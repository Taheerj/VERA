from __future__ import annotations

"""SQLite ledger. The file at data/vera.db is the memory that lasts."""

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

import numpy as np

from vera.memory.foods import FOODS
from vera.memory.schema import FTS, SCHEMA

VEC_DIM = 384


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.vec_ready = False
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA busy_timeout=5000")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.executescript(SCHEMA)
            self.conn.executescript(FTS)
            self.vec_ready = self._load_vec()
            self.conn.execute(
                "INSERT INTO meta(key, value) VALUES ('schema', '1') "
                "ON CONFLICT(key) DO UPDATE SET value='1'"
            )
            self.conn.commit()

    def _load_vec(self) -> bool:
        try:
            import sqlite_vec
        except ImportError:
            return False
        try:
            self.conn.enable_load_extension(True)
        except AttributeError:
            pass
        try:
            sqlite_vec.load(self.conn)
            self.conn.execute(
                f"CREATE VIRTUAL TABLE IF NOT EXISTS turns_vec USING vec0(embedding float[{VEC_DIM}])"
            )
            self.conn.execute(
                f"CREATE VIRTUAL TABLE IF NOT EXISTS facts_vec USING vec0(embedding float[{VEC_DIM}])"
            )
            return True
        except Exception:
            return False
        finally:
            try:
                self.conn.enable_load_extension(False)
            except Exception:
                pass

    def close(self) -> None:
        with self.lock:
            self.conn.close()

    def meta(self, key: str, default: str = "") -> str:
        rows = self.query("SELECT value FROM meta WHERE key = ?", (key,))
        if not rows:
            return default
        return str(rows[0]["value"])

    def set_meta(self, key: str, value: str) -> None:
        self.execute(
            "INSERT INTO meta(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def query(self, sql: str, params: tuple | list = ()) -> list[sqlite3.Row]:
        with self.lock:
            return list(self.conn.execute(sql, params))

    def execute(self, sql: str, params: tuple | list = ()) -> int:
        with self.lock:
            cursor = self.conn.execute(sql, params)
            self.conn.commit()
            return int(cursor.lastrowid or 0)

    def seed_foods(self) -> None:
        with self.lock:
            for food in FOODS:
                self.conn.execute(
                    """
                    INSERT INTO foods(name, aliases, kcal_per_100g, protein_per_100g, kcal_per_piece, protein_per_piece)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(name) DO NOTHING
                    """,
                    (
                        food["name"],
                        json.dumps(food["aliases"]),
                        food["kcal_per_100g"],
                        food["protein_per_100g"],
                        food["kcal_per_piece"],
                        food["protein_per_piece"],
                    ),
                )
            self.conn.commit()

    def find_food(self, name: str) -> sqlite3.Row | None:
        key = " ".join(name.lower().split())
        if not key:
            return None
        rows = self.query("SELECT * FROM foods")
        exact: sqlite3.Row | None = None
        partial: tuple[int, sqlite3.Row] | None = None
        for row in rows:
            names = [row["name"], *json.loads(row["aliases"])]
            for alias in names:
                alias_key = alias.lower()
                if key == alias_key:
                    return row
                if alias_key in key or key in alias_key:
                    if partial is None or len(alias_key) > partial[0]:
                        partial = (len(alias_key), row)
                        exact = row
        return exact if partial else None

    def correct_food(self, name: str, kcal_per_100g: float | None, protein_per_100g: float | None) -> str:
        row = self.find_food(name)
        if row is None:
            self.execute(
                """
                INSERT INTO foods(name, aliases, kcal_per_100g, protein_per_100g, kcal_per_piece, protein_per_piece)
                VALUES (?, '[]', ?, ?, NULL, NULL)
                """,
                (name.strip().lower(), kcal_per_100g, protein_per_100g),
            )
            return name.strip().lower()
        kcal = kcal_per_100g if kcal_per_100g is not None else row["kcal_per_100g"]
        protein = protein_per_100g if protein_per_100g is not None else row["protein_per_100g"]
        self.execute(
            "UPDATE foods SET kcal_per_100g = ?, protein_per_100g = ? WHERE id = ?",
            (kcal, protein, row["id"]),
        )
        return row["name"]

    def insert_turn(self, role: str, content: str) -> int:
        return self.execute(
            "INSERT INTO turns(role, content, created_at, compacted) VALUES (?, ?, ?, 0)",
            (role, content, now_iso()),
        )

    def create_chat(self, title: str = "New chat") -> int:
        now = now_iso()
        return self.execute(
            "INSERT INTO chats(title, created_at, updated_at) VALUES (?, ?, ?)",
            (title, now, now),
        )

    def list_chats(self, limit: int = 50) -> list[sqlite3.Row]:
        return self.query(
            "SELECT id, title, created_at, updated_at FROM chats ORDER BY updated_at DESC, id DESC LIMIT ?",
            (limit,),
        )

    def get_chat(self, chat_id: int) -> sqlite3.Row | None:
        rows = self.query(
            "SELECT id, title, created_at, updated_at FROM chats WHERE id = ?",
            (chat_id,),
        )
        return rows[0] if rows else None

    def chat_messages(self, chat_id: int) -> list[sqlite3.Row]:
        return self.query(
            "SELECT id, role, content, created_at FROM chat_messages WHERE chat_id = ? ORDER BY id ASC",
            (chat_id,),
        )

    def add_chat_message(self, chat_id: int, role: str, content: str) -> int:
        now = now_iso()
        row_id = self.execute(
            "INSERT INTO chat_messages(chat_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (chat_id, role, content, now),
        )
        self.execute("UPDATE chats SET updated_at = ? WHERE id = ?", (now, chat_id))
        return row_id

    def rename_chat(self, chat_id: int, title: str) -> None:
        cleaned = " ".join(title.split()).strip() or "New chat"
        self.execute(
            "UPDATE chats SET title = ?, updated_at = ? WHERE id = ?",
            (cleaned, now_iso(), chat_id),
        )

    def recent_turns(self, limit: int = 40, uncompacted_only: bool = False) -> list[sqlite3.Row]:
        if uncompacted_only:
            rows = self.query(
                "SELECT * FROM turns WHERE compacted = 0 ORDER BY id DESC LIMIT ?",
                (limit,),
            )
        else:
            rows = self.query("SELECT * FROM turns ORDER BY id DESC LIMIT ?", (limit,))
        return list(reversed(rows))

    def uncompacted_turns(self) -> list[sqlite3.Row]:
        return self.query("SELECT * FROM turns WHERE compacted = 0 ORDER BY id ASC")

    def mark_compacted(self, ids: list[int]) -> None:
        if not ids:
            return
        marks = ",".join("?" for _ in ids)
        with self.lock:
            self.conn.execute(f"UPDATE turns SET compacted = 1 WHERE id IN ({marks})", ids)
            self.conn.commit()

    def insert_fact(self, text: str, pinned: int = 0) -> int:
        existing = self.query("SELECT id FROM facts WHERE text = ?", (text.strip(),))
        if existing:
            return int(existing[0]["id"])
        return self.execute(
            "INSERT INTO facts(text, pinned, created_at) VALUES (?, ?, ?)",
            (text.strip(), pinned, now_iso()),
        )

    def replace_prefixed_fact(self, prefix: str, text: str) -> int:
        rows = self.query("SELECT id FROM facts WHERE text LIKE ?", (prefix + "%",))
        for row in rows:
            self.execute("DELETE FROM facts WHERE id = ?", (row["id"],))
        return self.insert_fact(text, pinned=1)

    def insert_journal(self, kind: str, text: str) -> int:
        cleaned = text.strip()
        if not cleaned:
            return 0
        last = self.query("SELECT text FROM journal ORDER BY id DESC LIMIT 1")
        if last and last[0]["text"] == cleaned:
            return 0
        return self.execute(
            "INSERT INTO journal(kind, text, created_at) VALUES (?, ?, ?)",
            (kind, cleaned, now_iso()),
        )

    def recent_journal(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.query("SELECT * FROM journal ORDER BY id DESC LIMIT ?", (limit,))

    def facts(self, limit: int = 12) -> list[sqlite3.Row]:
        return self.query(
            "SELECT * FROM facts ORDER BY pinned DESC, id DESC LIMIT ?",
            (limit,),
        )

    def latest_summary(self) -> str:
        rows = self.query("SELECT text FROM summaries ORDER BY id DESC LIMIT 1")
        return rows[0]["text"] if rows else ""

    def insert_summary(self, text: str, through_turn_id: int | None) -> int:
        return self.execute(
            "INSERT INTO summaries(text, through_turn_id, created_at) VALUES (?, ?, ?)",
            (text, through_turn_id, now_iso()),
        )

    def store_embedding(self, kind: str, row_id: int, vector: list[float]) -> None:
        array = np.asarray(vector, dtype=np.float32)
        if array.shape != (VEC_DIM,):
            return
        with self.lock:
            if self.vec_ready:
                try:
                    import sqlite_vec

                    table = "turns_vec" if kind == "turn" else "facts_vec"
                    blob = sqlite_vec.serialize_float32(array)
                    self.conn.execute(f"DELETE FROM {table} WHERE rowid = ?", (row_id,))
                    self.conn.execute(
                        f"INSERT INTO {table}(rowid, embedding) VALUES (?, ?)",
                        (row_id, blob),
                    )
                except Exception:
                    self.vec_ready = False
            if not self.vec_ready:
                self.conn.execute(
                    """
                    INSERT INTO embeddings(kind, row_id, vec) VALUES (?, ?, ?)
                    ON CONFLICT(kind, row_id) DO UPDATE SET vec = excluded.vec
                    """,
                    (kind, row_id, array.tobytes()),
                )
            self.conn.commit()

    def vector_search(self, kind: str, vector: list[float], pool: int) -> list[int]:
        array = np.asarray(vector, dtype=np.float32)
        with self.lock:
            if self.vec_ready:
                try:
                    import sqlite_vec

                    table = "turns_vec" if kind == "turn" else "facts_vec"
                    blob = sqlite_vec.serialize_float32(array)
                    rows = list(
                        self.conn.execute(
                            f"""
                            SELECT rowid FROM {table}
                            WHERE embedding MATCH ? AND k = ?
                            ORDER BY distance
                            """,
                            (blob, pool),
                        )
                    )
                    return [int(row[0]) for row in rows]
                except Exception:
                    self.vec_ready = False
            rows = list(
                self.conn.execute("SELECT row_id, vec FROM embeddings WHERE kind = ?", (kind,))
            )
        scored: list[tuple[float, int]] = []
        for row in rows:
            other = np.frombuffer(row["vec"], dtype=np.float32)
            if other.shape != array.shape:
                continue
            denom = float(np.linalg.norm(array) * np.linalg.norm(other))
            score = float(np.dot(array, other) / denom) if denom else 0.0
            scored.append((score, int(row["row_id"])))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [row_id for _, row_id in scored[:pool]]

    def log_meal(self, meal: str | None, items: list[dict], note: str | None = None) -> dict:
        meal_id = self.execute(
            "INSERT INTO meals(eaten_at, meal, note) VALUES (?, ?, ?)",
            (now_iso(), meal, note),
        )
        stored = []
        for item in items:
            self.execute(
                """
                INSERT INTO meal_items(meal_id, name, grams, pieces, kcal, protein, estimated)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    meal_id,
                    item["name"],
                    item.get("grams"),
                    item.get("pieces"),
                    item["kcal"],
                    item["protein"],
                    1 if item.get("estimated") else 0,
                ),
            )
            stored.append(item)
        kcal = round(sum(item["kcal"] for item in stored))
        protein = round(sum(item["protein"] for item in stored), 1)
        return {"meal_id": meal_id, "items": stored, "kcal": kcal, "protein": protein}

    def meals_between(self, start_iso: str, end_iso: str) -> list[dict]:
        meals = self.query(
            "SELECT * FROM meals WHERE eaten_at >= ? AND eaten_at < ? ORDER BY eaten_at",
            (start_iso, end_iso),
        )
        results = []
        for meal in meals:
            items = self.query("SELECT * FROM meal_items WHERE meal_id = ?", (meal["id"],))
            results.append(
                {
                    "id": meal["id"],
                    "eaten_at": meal["eaten_at"],
                    "meal": meal["meal"],
                    "items": [dict(item) for item in items],
                    "kcal": round(sum(item["kcal"] for item in items)),
                    "protein": round(sum(item["protein"] for item in items), 1),
                }
            )
        return results

    def log_weight(self, kg: float, note: str | None = None) -> int:
        return self.execute(
            "INSERT INTO weight_logs(logged_at, kg, note) VALUES (?, ?, ?)",
            (now_iso(), kg, note),
        )

    def latest_weight(self) -> sqlite3.Row | None:
        rows = self.query("SELECT * FROM weight_logs ORDER BY logged_at DESC, id DESC LIMIT 1")
        return rows[0] if rows else None

    def add_reminder(self, text: str, due_at: str) -> int:
        return self.execute(
            "INSERT INTO reminders(text, due_at, active, created_at) VALUES (?, ?, 1, ?)",
            (text, due_at, now_iso()),
        )

    def due_reminders(self, now: str) -> list[sqlite3.Row]:
        return self.query(
            "SELECT * FROM reminders WHERE active = 1 AND fired_at IS NULL AND due_at <= ? ORDER BY due_at",
            (now,),
        )

    def add_calendar(
        self,
        day: str,
        title: str,
        time_local: str | None = None,
        note: str | None = None,
        status: str = "expected",
    ) -> int:
        stamp = now_iso()
        return self.execute(
            """
            INSERT INTO calendar(day, time_local, title, note, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (day, time_local, title, note, status, stamp, stamp),
        )

    def calendar_between(self, start_day: str, end_day: str) -> list[sqlite3.Row]:
        return self.query(
            """
            SELECT * FROM calendar
            WHERE day >= ? AND day <= ?
            ORDER BY day, COALESCE(time_local, '99:99'), id
            """,
            (start_day, end_day),
        )

    def calendar_by_id(self, event_id: int) -> sqlite3.Row | None:
        rows = self.query("SELECT * FROM calendar WHERE id = ?", (event_id,))
        return rows[0] if rows else None

    def update_calendar(self, event_id: int, status: str | None = None, note: str | None = None) -> bool:
        current = self.calendar_by_id(event_id)
        if current is None:
            return False
        self.execute(
            "UPDATE calendar SET status = ?, note = ?, updated_at = ? WHERE id = ?",
            (
                status or current["status"],
                note if note is not None else current["note"],
                now_iso(),
                event_id,
            ),
        )
        return True

    def fire_reminder(self, reminder_id: int, when: str) -> None:
        self.execute(
            "UPDATE reminders SET fired_at = ?, active = 0 WHERE id = ?",
            (when, reminder_id),
        )

    def add_check(
        self,
        name: str,
        prompt: str,
        cadence: str,
        time_local: str | None,
        interval_minutes: int | None,
        expects: str | None,
        tool_name: str | None,
    ) -> int:
        return self.execute(
            """
            INSERT INTO checks(
                name, prompt, cadence, time_local, interval_minutes, expects, tool_name,
                active, awaiting, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 0, ?)
            """,
            (name, prompt, cadence, time_local, interval_minutes, expects, tool_name, now_iso()),
        )

    def active_checks(self) -> list[sqlite3.Row]:
        return self.query("SELECT * FROM checks WHERE active = 1 ORDER BY id")

    def all_checks(self) -> list[sqlite3.Row]:
        return self.query("SELECT * FROM checks ORDER BY id")

    def remove_check(self, check_id: int) -> None:
        self.execute(
            "UPDATE checks SET active = 0, awaiting = 0, removed_at = ? WHERE id = ?",
            (now_iso(), check_id),
        )

    def mark_check_fired(self, check_id: int, when: str, awaiting: bool) -> None:
        self.execute("UPDATE checks SET awaiting = 0 WHERE awaiting = 1")
        self.execute(
            "UPDATE checks SET last_fired_at = ?, awaiting = ? WHERE id = ?",
            (when, 1 if awaiting else 0, check_id),
        )

    def awaiting_check(self) -> sqlite3.Row | None:
        rows = self.query(
            "SELECT * FROM checks WHERE active = 1 AND awaiting = 1 ORDER BY last_fired_at DESC LIMIT 1"
        )
        return rows[0] if rows else None

    def answer_check(self, check_id: int, answer: str) -> None:
        self.execute(
            "INSERT INTO check_answers(check_id, answer, created_at) VALUES (?, ?, ?)",
            (check_id, answer, now_iso()),
        )
        self.execute("UPDATE checks SET awaiting = 0 WHERE id = ?", (check_id,))

    def set_check_tool(self, check_id: int, tool_name: str) -> None:
        self.execute("UPDATE checks SET tool_name = ? WHERE id = ?", (tool_name, check_id))

    def add_job(self, kind: str, payload: dict) -> int:
        return self.execute(
            "INSERT INTO jobs(kind, payload, status, created_at) VALUES (?, ?, 'pending', ?)",
            (kind, json.dumps(payload), now_iso()),
        )

    def pending_jobs(self) -> list[sqlite3.Row]:
        return self.query("SELECT * FROM jobs WHERE status = 'pending' ORDER BY id")

    def claim_job(self, job_id: int) -> None:
        self.execute("UPDATE jobs SET status = 'running' WHERE id = ?", (job_id,))

    def finish_job(self, job_id: int, status: str, result: str) -> None:
        self.execute(
            "UPDATE jobs SET status = ?, result = ?, finished_at = ? WHERE id = ?",
            (status, result, now_iso(), job_id),
        )

    def open_jobs(self) -> list[sqlite3.Row]:
        return self.query(
            "SELECT * FROM jobs WHERE status IN ('pending', 'running') ORDER BY id"
        )

    def upsert_plugin(self, name: str, path: str, source_hash: str, tested_at: str) -> None:
        self.execute(
            """
            INSERT INTO plugins(name, path, enabled, tested_at, source_hash)
            VALUES (?, ?, 1, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                path = excluded.path,
                enabled = 1,
                tested_at = excluded.tested_at,
                source_hash = excluded.source_hash
            """,
            (name, path, tested_at, source_hash),
        )

    def enabled_plugins(self) -> list[sqlite3.Row]:
        return self.query("SELECT * FROM plugins WHERE enabled = 1 ORDER BY name")

    def disable_plugin(self, name: str) -> None:
        self.execute("UPDATE plugins SET enabled = 0 WHERE name = ?", (name,))

    def today_bounds(self, moment: datetime | None = None) -> tuple[str, str]:
        moment = moment or datetime.now().astimezone()
        start = moment.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start.replace(hour=23, minute=59, second=59)
        from datetime import timedelta

        return start.isoformat(timespec="seconds"), (end + timedelta(seconds=1)).isoformat(timespec="seconds")

    def live_state(self, moment: datetime | None = None) -> str:
        moment = moment or datetime.now().astimezone()
        start, end = self.today_bounds(moment)
        meals = self.meals_between(start, end)
        from vera.memory.calendar import clock_line, describe

        lines = [clock_line(moment)]
        if meals:
            total = round(sum(meal["kcal"] for meal in meals))
            lines.append(f"Meals today ({total} calories):")
            for meal in meals:
                label = meal["meal"] or "meal"
                names = ", ".join(item["name"] for item in meal["items"])
                lines.append(f"- {label}: {names}, {meal['kcal']} calories")
        else:
            lines.append("Meals today: none logged.")
        weight = self.latest_weight()
        if weight:
            lines.append(f"Latest weight: {weight['kg']} kg at {weight['logged_at']}.")
        else:
            lines.append("Latest weight: none logged.")
        checks = self.active_checks()
        if checks:
            lines.append("Active checks:")
            for check in checks:
                schedule = check["time_local"] or f"every {check['interval_minutes']} minutes"
                tool = f", tool {check['tool_name']}" if check["tool_name"] else ""
                lines.append(f"- {check['name']}: {check['cadence']} at {schedule}{tool}. {check['prompt']}")
        else:
            lines.append("Active checks: none.")
        lines.append(describe(self, moment))
        waiting = self.awaiting_check()
        if waiting:
            lines.append(
                f"Waiting for a reply to '{waiting['name']}'"
                + (f" (expects {waiting['expects']})." if waiting["expects"] else ".")
            )
        jobs = self.open_jobs()
        if jobs:
            lines.append("Open jobs: " + ", ".join(f"{job['kind']} #{job['id']}" for job in jobs))
        facts = self.facts(12)
        pinned = [fact for fact in facts if fact["pinned"]]
        other = [fact for fact in facts if not fact["pinned"]]
        if pinned:
            lines.append("About the person you look after:")
            for fact in pinned:
                lines.append(f"- {fact['text']}")
        if other:
            lines.append("Other saved facts:")
            for fact in other:
                lines.append(f"- {fact['text']}")
        return "\n".join(lines)
