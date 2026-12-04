from vera.context.assemble import Counter, assemble, compact, message_tokens
from vera.memory.retrieve import remember_fact, search


def test_hybrid_search_finds_exact_terms(db, embedder):
    remember_fact(db, embedder, "Breakfast oats were 200 grams.")
    hits = search(db, embedder, "oats grams", k=3)
    assert hits
    assert any("oats" in hit["text"] for hit in hits)


def test_prompt_stays_inside_budget_and_keeps_live_state(db, embedder, registry):
    db.insert_turn("user", "OLDESTMARKER " + ("alpha " * 800))
    for index in range(4):
        db.insert_turn("user", f"middle {index} " + ("beta " * 800))
    db.insert_turn("user", "NEWESTMARKER " + ("gamma " * 800))
    counter = Counter()
    budget = 20000
    messages = assemble(db, embedder, registry, "", counter, budget, recent_scale=0.05)
    blob = "\n".join(message["content"] for message in messages)
    assert "Local time" in blob
    assert "NEWESTMARKER" in blob
    assert "OLDESTMARKER" not in blob
    assert message_tokens(counter, messages) <= budget
    assert [message["role"] for message in messages if message["role"] == "system"] == ["system"]
    assert messages[0]["role"] == "system"


def test_context_stays_in_the_one_opening_message(db, embedder, registry):
    db.insert_summary("She already logged breakfast.", None)
    db.insert_journal("learned", "The user's name is Sam.")
    messages = assemble(db, embedder, registry, "What do you know?", Counter(), 8000)
    assert [message["role"] for message in messages if message["role"] == "system"] == ["system"]
    assert messages[0]["role"] == "system"
    assert "Sam" in messages[0]["content"]
    assert "breakfast" in messages[0]["content"]


def test_the_current_line_is_not_pasted_twice(db, embedder, registry):
    db.insert_turn("user", "Hi Vera")
    db.insert_turn("user", "Hi vera")
    db.insert_turn("assistant", "Hi vera")
    db.insert_turn("user", "Hello, how are you today?")
    messages = assemble(db, embedder, registry, "Hello, how are you today?", Counter(), 8000)
    spoken = [(message["role"], message["content"]) for message in messages if message["role"] != "system"]
    assert spoken.count(("user", "Hello, how are you today?")) == 1
    assert sum(1 for role, content in spoken if role == "user" and content.lower() == "hi vera") == 1


def test_compaction_keeps_the_raw_transcript(db):
    for index in range(6):
        db.insert_turn("user", f"turn {index} " + ("detail " * 100))
    assert compact(db, Counter(), 40)
    assert db.latest_summary()
    rows = db.query("SELECT content, compacted FROM turns ORDER BY id")
    assert len(rows) == 6
    assert any(row["compacted"] == 1 for row in rows)
    assert "turn 0" in rows[0]["content"]
