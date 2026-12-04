from datetime import datetime

from vera.cognition.reflect import decide
from vera.memory.calendar import clock_line, describe


class Asking:
    ready = True

    def complete(self, messages, max_tokens):
        blob = messages[-1]["content"]
        assert datetime.now().astimezone().strftime("%A") in blob
        assert "should have happened by now" in blob
        assert "dentist" in blob
        return type("Result", (), {"text": "Did the dentist happen?"})()


def test_the_clock_names_the_day_and_a_missed_event_stays_open(db):
    moment = datetime(2026, 12, 2, 18, 5, tzinfo=datetime.now().astimezone().tzinfo)
    assert moment.strftime("%A") == "Wednesday"
    db.add_calendar("2026-12-02", "dentist", "09:00")
    text = describe(db, moment)
    state = db.live_state(moment)
    assert clock_line(moment) in state
    assert "Wednesday 02 December 2026, 18:05" in state
    assert "dentist" in text
    assert "should have happened by now" in text
    db.update_calendar(1, "happened", "done")
    assert "should have happened by now" not in describe(db, moment)
    assert "[happened]" in describe(db, moment)


def test_a_check_can_ask_about_the_calendar(db, embedder):
    today = datetime.now().astimezone().date().isoformat()
    db.add_calendar(today, "dentist", "00:01")
    check = {
        "name": "evening",
        "prompt": "Anything I should know about today?",
    }
    spoken = decide(db, embedder, Asking(), check)
    assert spoken == "Did the dentist happen?"


def test_calendar_tools_write_and_mark(db, registry):
    added = registry.call("add_calendar_event", {"title": "call mom", "day": "tomorrow", "time_local": "15:30"})
    assert "call mom" in added["text"]
    marked = registry.call("mark_calendar_event", {"title": "call mom", "status": "skipped"})
    assert "skipped" in marked["text"]
    assert db.calendar_between("0001-01-01", "9999-12-31")[0]["status"] == "skipped"
