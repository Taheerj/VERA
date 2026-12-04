from datetime import datetime, timedelta

from vera.cognition.scheduler import Scheduler, is_due
from vera.turn import handle_utterance


class Mouth:
    def __init__(self):
        self.lines = []

    def speak(self, text):
        self.lines.append(text)


def test_add_list_and_remove_check(db, embedder, registry):
    spoken = handle_utterance(
        db,
        embedder,
        registry,
        "Every morning, ask me to weigh myself and tell you the number",
    )
    assert "weight" in spoken.lower()
    listed = handle_utterance(db, embedder, registry, "What are you checking?")
    assert "weight" in listed.lower()
    removed = handle_utterance(db, embedder, registry, "Remove the weight check")
    assert "stopped" in removed.lower()
    still = db.query("SELECT active, removed_at FROM checks")
    assert still[0]["active"] == 0
    assert still[0]["removed_at"]


def test_daily_check_speaks_once(db, tmp_path):
    check_id = db.add_check("weight", "What is your weight?", "daily", "08:00", None, "weight", None)
    yesterday = (datetime.now().astimezone() - timedelta(days=1)).isoformat(timespec="seconds")
    db.execute("UPDATE checks SET created_at = ? WHERE id = ?", (yesterday, check_id))
    now = datetime.now().astimezone().replace(hour=9, minute=0, second=0, microsecond=0)
    row = db.active_checks()[0]
    assert is_due(row, now)
    mouth = Mouth()
    scheduler = Scheduler(db, mouth, tmp_path)
    first = scheduler.tick(now)
    second = scheduler.tick(now)
    assert first == ["What is your weight?"]
    assert second == []
    assert db.awaiting_check()["name"] == "weight"


def test_weekday_check_waits_on_saturday(db):
    check_id = db.add_check("vitamins", "Did you take your vitamins?", "weekdays", "09:00", None, None, None)
    created = datetime(2026, 12, 1, 8, 0, tzinfo=datetime.now().astimezone().tzinfo).isoformat()
    db.execute("UPDATE checks SET created_at = ? WHERE id = ?", (created, check_id))
    saturday = datetime(2026, 12, 5, 10, 0, tzinfo=datetime.now().astimezone().tzinfo)
    assert saturday.weekday() == 5
    assert is_due(db.active_checks()[0], saturday) is False


def test_reminder_and_research_job(db, tmp_path, monkeypatch):
    monkeypatch.setattr(
        "vera.cognition.scheduler.search_web",
        lambda query: [{"title": "oats", "text": "Oats are a whole grain."}],
    )
    past = (datetime.now().astimezone() - timedelta(minutes=1)).isoformat(timespec="seconds")
    db.add_reminder("stretch", past)
    db.add_job("research", {"query": "oats"})
    mouth = Mouth()
    spoken = Scheduler(db, mouth, tmp_path).tick()
    assert any(line.startswith("Reminder: stretch") for line in spoken)
    assert any("whole grain" in line for line in spoken)
    assert Scheduler(db, mouth, tmp_path).tick() == []
