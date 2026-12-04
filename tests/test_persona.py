from types import SimpleNamespace

from vera.brain.protocol import BrainResult
from vera.cognition.overhear import consider
from vera.cognition.persona import levels, narrates_bookkeeping, save_levels, settle
from vera.context.assemble import assemble
from vera.turn import handle_utterance


def test_a_question_makes_her_curious_then_settles(db):
    assert settle(db, "What's going on?") == "curious"
    assert settle(db, "And how come the mail is late?") == "steady"


def test_worry_and_a_joke_move_her(db):
    assert settle(db, "I'm worried about the scan") == "concerned"
    assert settle(db, "haha that was a joke") == "amused"


def test_personality_levels_are_saved_and_spoken(db, embedder, registry):
    assert levels(db) == {"humor": 4, "dramatic": 2, "empathy": 6, "warmth": 5, "blunt": 4}
    saved = save_levels(db, {"humor": 10, "dramatic": 99, "empathy": "nope"})
    assert saved["humor"] == 10
    assert saved["dramatic"] == 10
    assert saved["empathy"] == 6
    again = save_levels(db, {"warmth": 1})
    assert again["humor"] == 10
    assert again["warmth"] == 1
    messages = assemble(db, embedder, registry, "Hello", __import__("vera.context.assemble", fromlist=["Counter"]).Counter(), 8000)
    voice = messages[0]["content"]
    assert "Humor 10" in voice
    assert "openly funny" in voice
    assert "Warmth 1" in voice
    assert "cool and spare" in voice


def test_the_prompt_carries_her_mood(db, embedder, registry):
    settle(db, "What's going on?")
    messages = assemble(db, embedder, registry, "What's going on?", __import__("vera.context.assemble", fromlist=["Counter"]).Counter(), 8000)
    assert "Mood right now" in messages[0]["content"]
    assert "web search" in messages[0]["content"]
    assert "what was actually said" not in messages[0]["content"]
    heard = assemble(
        db,
        embedder,
        registry,
        "Transcript: what's going on",
        __import__("vera.context.assemble", fromlist=["Counter"]).Counter(),
        8000,
        heard=True,
    )
    assert "what was actually said" in heard[0]["content"]
    assert "sharp friend" in messages[0]["content"]
    assert messages[0]["role"] == "system"


def test_a_filing_reply_is_replaced_with_an_answer(db, embedder, registry):
    class FilingBrain:
        ready = True

        def complete(self, messages, max_tokens):
            if any("as yourself" in str(message["content"]) for message in messages):
                return BrainResult(text="Quiet afternoon. Nothing new since you last looked.", tool_calls=[])
            return BrainResult(
                text="I just listened to you asking 'what's going on?' and I stored it.",
                tool_calls=[],
            )

    spoken = handle_utterance(
        db,
        embedder,
        registry,
        "What's going on?",
        brain=FilingBrain(),
        config=SimpleNamespace(input_budget=4000, reply_tokens=200),
    )
    assert spoken == "Quiet afternoon. Nothing new since you last looked."
    assert narrates_bookkeeping("I just listened to you asking 'what's going on?' and I stored it")
    assert not narrates_bookkeeping(spoken)


def test_overheard_filing_stays_quiet(db, embedder, registry):
    class FilingBrain:
        ready = True

        def complete(self, messages, max_tokens):
            return BrainResult(
                text="I just listened to you asking 'what's going on?' and I stored it.",
                tool_calls=[],
            )

    assert consider(db, embedder, registry, "What's going on over there?", brain=FilingBrain()) is None
