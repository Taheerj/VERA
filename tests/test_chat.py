from vera.brain.protocol import BrainResult, ToolCall
from vera.chat import answer
from vera.memory.portrait import known_as


class CopyBrain:
    ready = True

    def complete(self, messages, max_tokens):
        heard = messages[-1]["content"]
        assert messages[0]["role"] == "system"
        assert "written chat" in messages[0]["content"]
        assert "no length limit" in messages[0]["content"]
        return BrainResult(text=f"I heard {heard}", tool_calls=[])


def test_a_chat_keeps_its_own_history(db, embedder):
    first = db.create_chat()
    second = db.create_chat()
    answer(db, embedder, CopyBrain(), first, "My name is Sam", 40)
    answer(db, embedder, CopyBrain(), second, "What is for dinner?", 40)

    first_lines = [row["content"] for row in db.chat_messages(first)]
    second_lines = [row["content"] for row in db.chat_messages(second)]
    assert first_lines == ["My name is Sam", "I heard My name is Sam"]
    assert second_lines == ["What is for dinner?", "I heard What is for dinner?"]
    assert db.get_chat(first)["title"] == "My name is Sam"
    assert known_as(db) == "Sam"
    titles = [row["title"] for row in db.list_chats()]
    assert titles[0] == "What is for dinner?"


def test_a_second_line_stays_in_the_same_chat(db, embedder):
    chat_id = db.create_chat()
    answer(db, embedder, CopyBrain(), chat_id, "Hello Vera", 40)
    answer(db, embedder, CopyBrain(), chat_id, "And again", 40)
    roles = [row["role"] for row in db.chat_messages(chat_id)]
    assert roles == ["user", "assistant", "user", "assistant"]
    assert db.get_chat(chat_id)["title"] == "Hello Vera"


def test_a_web_search_is_folded_into_the_reply(db, embedder, tmp_path):
    from vera.tools.registry import Registry, Tool, ToolContext

    class SearchBrain:
        ready = True

        def __init__(self) -> None:
            self.calls = 0

        def complete(self, messages, max_tokens):
            self.calls += 1
            if self.calls == 1:
                assert "search_web" in messages[0]["content"]
                return BrainResult(text="", tool_calls=[ToolCall("search_web", {"query": "Lisbon weather"})])
            assert "Sunny in Lisbon" in messages[-1]["content"]
            return BrainResult(text="It is sunny in Lisbon.", tool_calls=[])

    registry = Registry(ToolContext(db, embedder, tmp_path, tmp_path))
    registry.add(
        Tool(
            name="search_web",
            description="Search the web.",
            parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
            fn=lambda args: {"text": "Sunny in Lisbon."},
        )
    )
    chat_id = db.create_chat()
    spoken = answer(db, embedder, SearchBrain(), chat_id, "What's the weather in Lisbon?", 40, registry)
    assert spoken == "It is sunny in Lisbon."


def test_an_old_novel_stays_out_of_the_next_prompt(db, embedder):
    chat_id = db.create_chat()
    db.add_chat_message(chat_id, "assistant", "word " * 20000)

    class Brain:
        ready = True

        def complete(self, messages, max_tokens):
            self.size = sum(len(message["content"]) for message in messages)
            self.budget = max_tokens
            return BrainResult(text="Done.", tool_calls=[])

    brain = Brain()
    spoken = answer(db, embedder, brain, chat_id, "Go on", -1)
    assert spoken == "Done."
    assert brain.budget < 0
    assert brain.size < 12000


def test_chat_can_call_every_tool_that_is_not_the_microphone(db, embedder, tmp_path):
    from vera.tools.build import build_registry
    from vera.tools.registry import ToolContext

    class Peek:
        ready = True

        def complete(self, messages, max_tokens):
            self.system = messages[0]["content"]
            return BrainResult(text="Ok.", tool_calls=[])

    registry = build_registry(ToolContext(db, embedder, tmp_path, tmp_path))
    brain = Peek()
    chat_id = db.create_chat()
    answer(db, embedder, brain, chat_id, "What can you do?", 40, registry)
    for name in (
        "log_meal",
        "correct_food",
        "log_weight",
        "set_reminder",
        "remember_fact",
        "add_calendar_event",
        "mark_calendar_event",
        "add_check",
        "remove_check",
        "list_checks",
        "drop_tool",
        "recall",
        "search_web",
        "start_job",
        "write_markdown",
        "write_tool",
    ):
        assert name in brain.system


def test_she_waits_when_the_model_is_absent(db, embedder):
    chat_id = db.create_chat()
    spoken = answer(db, embedder, None, chat_id, "Are you there?", 40)
    assert "isn't in yet" in spoken
    assert db.chat_messages(chat_id)[-1]["content"] == spoken
