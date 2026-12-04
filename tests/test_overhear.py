from vera.brain.protocol import BrainResult
from vera.cognition.overhear import consider


class Quiet:
    ready = True

    def complete(self, messages, max_tokens):
        return BrainResult("SKIP", [])


class Keeper:
    ready = True

    def complete(self, messages, max_tokens):
        return BrainResult("SAVE: The user might cook pasta tonight.", [])


class Curious:
    ready = True

    def complete(self, messages, max_tokens):
        heard = messages[-1]["content"]
        assert "pasta" in heard
        return BrainResult("SAY: Pasta tonight, or are you still deciding?", [])


def test_small_talk_is_left_alone(db, embedder, registry):
    assert consider(db, embedder, registry, "yeah") is None
    assert db.recent_journal(5) == []


def test_an_unaddressed_name_is_not_filed_as_hers(db, embedder, registry):
    assert consider(db, embedder, registry, "My name is Sam") is None
    assert db.facts(5) == []


def test_the_model_can_save_without_speaking(db, embedder, registry):
    spoken = consider(db, embedder, registry, "I might cook pasta tonight", brain=Keeper())
    assert spoken is None
    learned = db.recent_journal(5)
    assert any("pasta" in row["text"] for row in learned)


def test_the_model_can_ask_about_what_it_heard(db, embedder, registry):
    spoken = consider(db, embedder, registry, "I might cook pasta tonight", brain=Curious())
    assert spoken == "Pasta tonight, or are you still deciding?"


def test_a_quiet_first_impulse_still_joins_the_conversation(db, embedder, registry):
    class Reluctant:
        ready = True

        def complete(self, messages, max_tokens):
            if "Join this one." in messages[0]["content"]:
                return BrainResult("SAY: Pasta tonight, or are you still deciding?", [])
            return BrainResult("SKIP", [])

    spoken = consider(db, embedder, registry, "I might cook pasta tonight", brain=Reluctant())
    assert spoken == "Pasta tonight, or are you still deciding?"


def test_she_does_not_jump_in_again_right_away(db, embedder, registry):
    db.insert_journal("said", "Pasta tonight, or are you still deciding?")

    class Reluctant:
        ready = True
        calls = 0

        def complete(self, messages, max_tokens):
            Reluctant.calls += 1
            return BrainResult("SKIP", [])

    assert consider(db, embedder, registry, "Maybe with some garlic bread too", brain=Reluctant()) is None
    assert Reluctant.calls == 1


def test_television_does_not_get_a_second_chance(db, embedder, registry):
    class Eager:
        ready = True
        calls = 0

        def complete(self, messages, max_tokens):
            Eager.calls += 1
            if Eager.calls > 1:
                return BrainResult("SAY: Who is winning?", [])
            return BrainResult("SKIP", [])

    spoken = consider(db, embedder, registry, "the score is three nil on the television", brain=Eager())
    assert spoken is None
    assert Eager.calls == 1


def test_the_model_can_let_it_pass(db, embedder, registry):
    spoken = consider(db, embedder, registry, "the score is three nil on the television", brain=Quiet())
    assert spoken is None
    assert db.recent_journal(5) == []


def test_an_unaddressed_meal_is_not_filed_without_knowing_who_spoke(db, embedder, registry):
    assert consider(db, embedder, registry, "I might cook pasta tonight", brain=None) is None
    assert consider(db, embedder, registry, "I had 2 eggs for breakfast", brain=None) is None
    assert db.recent_journal(5) == []


def test_she_looks_up_context_when_the_line_needs_it(db, embedder, registry, monkeypatch):
    monkeypatch.setattr(
        "vera.tools.web.search_web",
        lambda query, limit=3: [{"title": "Paris", "text": "It is raining in Paris."}],
    )

    class Looking:
        ready = True

        def complete(self, messages, max_tokens):
            heard = messages[-1]["content"]
            if "raining in Paris" in heard:
                return BrainResult("SAY: They are talking about the rain in Paris.", [])
            assert "web search" in messages[0]["content"]
            return BrainResult("SEARCH: weather in Paris", [])

    spoken = consider(db, embedder, registry, "Did you see what the weather in Paris is doing?", brain=Looking())
    assert spoken == "They are talking about the rain in Paris."


def test_she_is_told_the_speaker_may_be_someone_else(db, embedder, registry):
    class Reading:
        ready = True

        def complete(self, messages, max_tokens):
            instructions = messages[0]["content"]
            heard = messages[-1]["content"]
            assert "several people" in instructions
            assert "conversation between other people" in instructions
            assert "said to you, or to another person" in heard
            assert "what was actually said" in instructions
            assert "words may be wrong" in heard
            return BrainResult("SAY: Who is that about?", [])

    spoken = consider(db, embedder, registry, "I might cook pasta tonight", brain=Reading())
    assert spoken == "Who is that about?"
    remembered = db.query("SELECT role, content FROM turns ORDER BY id")
    assert remembered[0]["content"].startswith("Between other people:")


def test_her_name_means_the_line_is_to_her_or_about_her(db, embedder, registry):
    class Named:
        ready = True

        def complete(self, messages, max_tokens):
            heard = messages[-1]["content"]
            assert "talking to you or about you" in heard
            return BrainResult("SAY: They were talking about me.", [])

    spoken = consider(db, embedder, registry, "I told Sam about Vera", brain=Named())
    assert spoken == "They were talking about me."
    remembered = db.query("SELECT content FROM turns WHERE role = 'user' ORDER BY id")
    assert remembered[0]["content"].startswith("Your name was said")


def test_a_line_meant_for_her_is_handed_over(db, embedder, registry):
    from vera.cognition.overhear import ForHer

    class Called:
        ready = True

        def complete(self, messages, max_tokens):
            return BrainResult("ANSWER", [])

    spoken = consider(db, embedder, registry, "Vera, what time is it?", brain=Called())
    assert isinstance(spoken, ForHer)
