from __future__ import annotations

import re

from vera.memory.db import Database
from vera.memory.embed import HashEmbedder

RRF_K = 60


def _fts_query(text: str) -> str | None:
    words = re.findall(r"\w+", text.lower())
    if not words:
        return None
    return " OR ".join(f'"{word}"' for word in words[:12])


def _rrf(lists: list[list[tuple[str, int]]]) -> list[tuple[str, int]]:
    scores: dict[tuple[str, int], float] = {}
    for ranked in lists:
        for rank, key in enumerate(ranked):
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
    return sorted(scores, key=lambda key: scores[key], reverse=True)


def index_text(db: Database, embedder, kind: str, row_id: int, text: str) -> None:
    if not text.strip():
        return
    vector = embedder.embed([text])[0]
    db.store_embedding(kind, row_id, vector)


def remember_turn(db: Database, embedder, role: str, content: str) -> int:
    row_id = db.insert_turn(role, content)
    index_text(db, embedder, "turn", row_id, content)
    from vera.memory.journal import record

    record(db, {"user": "heard", "assistant": "said"}.get(role, "did"), content)
    return row_id


def remember_fact(db: Database, embedder, text: str, pinned: int = 0) -> int:
    row_id = db.insert_fact(text, pinned=pinned)
    index_text(db, embedder, "fact", row_id, text)
    from vera.memory.journal import record

    record(db, "learned", text)
    return row_id


def _fts_ids(db: Database, table: str, column: str, match: str, pool: int) -> list[int]:
    try:
        rows = db.query(
            f"SELECT rowid FROM {table} WHERE {table} MATCH ? ORDER BY bm25({table}) LIMIT ?",
            (match, pool),
        )
    except Exception:
        return []
    return [int(row["rowid"]) for row in rows]


def search(db: Database, embedder, query: str, k: int = 5, pool: int = 40) -> list[dict]:
    match = _fts_query(query)
    fts_keys: list[tuple[str, int]] = []
    if match:
        fts_keys.extend(("turn", row_id) for row_id in _fts_ids(db, "turns_fts", "content", match, pool))
        fts_keys.extend(("fact", row_id) for row_id in _fts_ids(db, "facts_fts", "text", match, pool))
    vector = embedder.embed([query])[0]
    vec_keys = [("turn", row_id) for row_id in db.vector_search("turn", vector, pool)]
    vec_keys.extend(("fact", row_id) for row_id in db.vector_search("fact", vector, pool))
    ranked = _rrf([fts_keys, vec_keys])[:k]
    hits = []
    for kind, row_id in ranked:
        if kind == "turn":
            rows = db.query("SELECT id, role, content FROM turns WHERE id = ?", (row_id,))
            if rows:
                hits.append(
                    {
                        "kind": "turn",
                        "id": row_id,
                        "text": f"{rows[0]['role']}: {rows[0]['content']}",
                    }
                )
        else:
            rows = db.query("SELECT id, text FROM facts WHERE id = ?", (row_id,))
            if rows:
                hits.append({"kind": "fact", "id": row_id, "text": rows[0]["text"]})
    return hits


def default_embedder():
    return HashEmbedder()
