from datetime import datetime, timedelta

from vera.activity import disable, enable, keep, note
from vera.brain.protocol import BrainResult
from vera.cognition.scheduler import Scheduler
from vera.memory.journal import recall, record
from vera.turn import handle_utterance


class Mouth:
    def __init__(self):
        self.lines = []

    def speak(self, text):
        self.lines.append(text)


class QuietBrain:
    ready = True

    def complete(self, messages, max_tokens):
        return BrainResult(text="SKIP", tool_calls=[])


class NamedBrain:
    ready = True

    def complete(self, messages, max_tokens):
        blob = messages[-1]["content"]
        assert "Taheer" in blob
        assert "weight was 82" in blob
        return BrainResult(text="Taheer, you already logged 82 kilograms.", tool_calls=[])


def test_a_greeting_comes_from_the_model(db, embedder, registry):
    from types import SimpleNamespace

    class GreetBrain:
        ready = True

        def complete(self, messages, max_tokens):
            asked = messages[-1]["content"]
            if "how are you" in asked.lower():
                return BrainResult(text="I'm well. How are you?", tool_calls=[])
            return BrainResult(text="Hello. What do you need?", tool_calls=[])

    config = SimpleNamespace(input_budget=4000, reply_tokens=200)
    hello = handle_utterance(db, embedder, registry, "Hi Vera", brain=GreetBrain(), config=config)
    assert hello == "Hello. What do you need?"
    again = handle_utterance(db, embedder, registry, "Hello, how are you today?", brain=GreetBrain(), config=config)
    assert again == "I'm well. How are you?"


def test_a_copied_line_is_sent_back_to_the_model(db, embedder, registry):
    from types import SimpleNamespace

    class CopyBrain:
        ready = True

        def complete(self, messages, max_tokens):
            if any("your own words" in str(message["content"]) for message in messages):
                return BrainResult(text="Here is something useful about today.", tool_calls=[])
            return BrainResult(text="Hi vera", tool_calls=[])

    db.insert_turn("user", "Hi vera")
    db.insert_turn("assistant", "Hi vera")
    config = SimpleNamespace(input_budget=4000, reply_tokens=200)
    spoken = handle_utterance(
        db,
        embedder,
        registry,
        "Tell me something useful about the day",
        brain=CopyBrain(),
        config=config,
    )
    assert spoken == "Here is something useful about today."


def test_a_long_copied_answer_is_sent_back_to_the_model(db, embedder, registry):
    from types import SimpleNamespace

    copied = "I have 1066 calories logged for breakfast. I have a few notes in memory."

    class CopyBrain:
        ready = True

        def complete(self, messages, max_tokens):
            if any("your own words" in str(message["content"]) for message in messages):
                return BrainResult(text="The notes mention breakfast.", tool_calls=[])
            return BrainResult(text=copied, tool_calls=[])

    db.insert_turn("assistant", copied)
    config = SimpleNamespace(input_budget=4000, reply_tokens=200)
    spoken = handle_utterance(
        db,
        embedder,
        registry,
        "What notes do you have logged?",
        brain=CopyBrain(),
        config=config,
    )
    assert spoken == "The notes mention breakfast."


def test_recall_puts_the_newer_match_first(db, embedder):
    older = record(db, "heard", "weight was 90 kilograms")
    newer = record(db, "heard", "weight was 82 kilograms")
    stale = (datetime.now().astimezone() - timedelta(days=3)).isoformat(timespec="seconds")
    db.execute("UPDATE journal SET created_at = ? WHERE id = ?", (stale, older))
    hits = recall(db, embedder, "weight", k=2)
    assert hits
    assert "82" in hits[0]["text"]
    assert newer


def test_activity_lines_are_kept_in_the_log(db):
    lines = []
    enable(lambda message, flush=False: lines.append(message))
    keep(lambda kind, text: record(db, kind, text))
    try:
        note("hearing  someone is speaking")
        note("thinking  Downloading the model, 40%, 2.0 GB of 5.0 GB")
        note("schedule  07:30, no checks, nothing to say")
    finally:
        disable()
    rows = db.recent_journal(10)
    texts = [row["text"] for row in rows]
    assert any("someone is speaking" in text for text in texts)
    assert not any("Downloading the model," in text for text in texts)
    assert not any("nothing to say" in text for text in texts)


def test_she_learns_a_name_and_replaces_it(db, embedder, registry):
    first = handle_utterance(db, embedder, registry, "My name is Taheer")
    assert "Taheer" in first
    second = handle_utterance(db, embedder, registry, "Call me Sam")
    assert "Sam" in second
    known = handle_utterance(db, embedder, registry, "What do you know about me?")
    assert "Sam" in known
    assert "Taheer" not in known
    mixed = handle_utterance(db, embedder, registry, "My name is Taheer and I had 2 eggs")
    assert "egg" in mixed.lower()
    assert "Taheer" in handle_utterance(db, embedder, registry, "What's my name?")
    handle_utterance(db, embedder, registry, "I wake up at 7:30")
    day = handle_utterance(db, embedder, registry, "What happened today?")
    assert "wake up at 7:30" in day


def test_a_scheduled_prompt_can_stay_quiet_or_use_the_log(db, embedder, tmp_path):
    check_id = db.add_check("weight", "What is your weight?", "daily", "08:00", None, "weight", None)
    yesterday = (datetime.now().astimezone() - timedelta(days=1)).isoformat(timespec="seconds")
    db.execute("UPDATE checks SET created_at = ? WHERE id = ?", (yesterday, check_id))
    now = datetime.now().astimezone().replace(hour=9, minute=0, second=0, microsecond=0)
    record(db, "heard", "weight was 82 kilograms")
    db.insert_fact("The user's name is Taheer.", pinned=1)

    quiet = Mouth()
    Scheduler(db, quiet, tmp_path, reflect=lambda check: __import__(
        "vera.cognition.reflect", fromlist=["decide"]
    ).decide(db, embedder, QuietBrain(), check)).tick(now)
    assert quiet.lines == []
    assert any("Stayed quiet" in row["text"] for row in db.recent_journal(5))

    db.execute("UPDATE checks SET last_fired_at = NULL WHERE id = ?", (check_id,))
    named = Mouth()

    def reflect(check):
        from vera.cognition.reflect import decide

        return decide(db, embedder, NamedBrain(), check)

    spoken = Scheduler(db, named, tmp_path, reflect=reflect).tick(now)
    assert spoken == ["Taheer, you already logged 82 kilograms."]


def test_an_open_think_block_does_not_reach_her_voice():
    from vera.brain.worker import _close_thinking, _strip_think

    closed = _close_thinking("assistant\n<think>\n")
    assert closed.endswith("<think>\n\n</think>\n\n")
    assert _close_thinking("assistant\n<think>\n\n</think>\n\n").endswith("</think>\n\n")
    assert _strip_think("<think>a long pause</think>\nHello.") == "Hello."
