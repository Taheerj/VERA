from __future__ import annotations

from datetime import datetime

from vera.memory.retrieve import _fts_query


def record(db, kind: str, text: str) -> int:
    cleaned = " ".join(text.split())
    if not cleaned or not _worth_keeping(cleaned):
        return 0
    return db.insert_journal(kind, cleaned)


def recent_lines(db, limit: int = 8) -> str:
    rows = list(reversed(db.recent_journal(limit)))
    if not rows:
        return ""
    return "\n".join(f"- {_clock(row['created_at'])} {row['kind']}: {row['text']}" for row in rows)


def recall(db, embedder, query: str, k: int = 8) -> list[dict]:
    """Newest events come first. Older lines surface only when they match the question."""
    now = datetime.now().astimezone()
    scored: dict[str, tuple[float, str]] = {}

    def offer(text: str, when: str, rank: int, matched: bool, pinned: bool = False) -> None:
        cleaned = text.strip()
        if not cleaned:
            return
        freshness = _freshness(when, now)
        score = freshness
        if matched:
            score += 1.2 / (rank + 1)
        if pinned:
            score += 0.7
        if not matched and not pinned and rank >= 6:
            return
        previous = scored.get(cleaned)
        if previous is None or score > previous[0]:
            scored[cleaned] = (score, when)

    for rank, row in enumerate(db.recent_journal(30)):
        offer(f"{row['kind']}: {row['text']}", row["created_at"], rank, matched=False)
    turns = db.query("SELECT id, role, content, created_at FROM turns ORDER BY id DESC LIMIT 20")
    for rank, row in enumerate(turns):
        offer(f"{row['role']}: {row['content']}", row["created_at"], rank, matched=False)
    for fact in db.facts(12):
        if fact["pinned"]:
            offer(fact["text"], fact["created_at"], 0, matched=False, pinned=True)

    match = _fts_query(query)
    if match:
        for rank, row in enumerate(_matches(db, "journal_fts", "journal", match)):
            offer(f"{row['kind']}: {row['text']}", row["created_at"], rank, matched=True)
        for rank, row in enumerate(_matches(db, "facts_fts", "facts", match)):
            offer(row["text"], row["created_at"], rank, matched=True, pinned=bool(row["pinned"]))
        for rank, row in enumerate(_matches(db, "turns_fts", "turns", match)):
            offer(f"{row['role']}: {row['content']}", row["created_at"], rank, matched=True)
    if embedder is not None and query.strip():
        vector = embedder.embed([query])[0]
        for rank, row_id in enumerate(db.vector_search("fact", vector, 8)):
            rows = db.query("SELECT text, pinned, created_at FROM facts WHERE id = ?", (row_id,))
            if rows:
                offer(rows[0]["text"], rows[0]["created_at"], rank, matched=True, pinned=bool(rows[0]["pinned"]))
        for rank, row_id in enumerate(db.vector_search("turn", vector, 8)):
            rows = db.query("SELECT role, content, created_at FROM turns WHERE id = ?", (row_id,))
            if rows:
                offer(f"{rows[0]['role']}: {rows[0]['content']}", rows[0]["created_at"], rank, matched=True)

    ordered = sorted(scored.items(), key=lambda item: (item[1][0], item[1][1]), reverse=True)
    return [{"text": text, "at": when} for text, (_score, when) in ordered[:k]]


def _matches(db, fts: str, table: str, match: str) -> list:
    try:
        if table == "journal":
            sql = f"""
                SELECT journal.kind, journal.text, journal.created_at
                FROM {fts}
                JOIN journal ON journal.id = {fts}.rowid
                WHERE {fts} MATCH ?
                ORDER BY bm25({fts})
                LIMIT 12
            """
        elif table == "facts":
            sql = f"""
                SELECT facts.text, facts.pinned, facts.created_at
                FROM {fts}
                JOIN facts ON facts.id = {fts}.rowid
                WHERE {fts} MATCH ?
                ORDER BY bm25({fts})
                LIMIT 8
            """
        else:
            sql = f"""
                SELECT turns.role, turns.content, turns.created_at
                FROM {fts}
                JOIN turns ON turns.id = {fts}.rowid
                WHERE {fts} MATCH ?
                ORDER BY bm25({fts})
                LIMIT 8
            """
        return db.query(sql, (match,))
    except Exception:
        return []


def _freshness(stamp: str, now: datetime) -> float:
    try:
        then = datetime.fromisoformat(stamp)
    except ValueError:
        return 0.2
    if then.tzinfo is None and now.tzinfo is not None:
        then = then.replace(tzinfo=now.tzinfo)
    hours = max(0.0, (now - then).total_seconds() / 3600)
    return 0.15 + 0.85 * (0.5 ** (hours / 12))


def _clock(stamp: str) -> str:
    if "T" in stamp:
        return stamp.split("T", 1)[1][:5]
    return stamp[:5]


def _worth_keeping(text: str) -> bool:
    if "Downloading the model," in text:
        return False
    if text.startswith("schedule") and "nothing to say" in text and "due " not in text:
        return False
    return True
