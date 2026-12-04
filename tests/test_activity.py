from datetime import datetime, timedelta

from vera.activity import enable, note
from vera.cognition.scheduler import Scheduler
from vera.tray import Status


def test_activity_shows_state_changes_and_skips_repeats():
    from vera.activity import disable

    lines = []
    enable(lambda message, flush=False: lines.append(message))
    try:
        status = Status()
        status.set("listening", "microphone open")
        status.set("listening", "microphone open")
        status.set("thinking", "log breakfast")
    finally:
        disable()
    assert any("listening  microphone open" in line for line in lines)
    assert sum("listening  microphone open" in line for line in lines) == 1
    assert any("thinking  log breakfast" in line for line in lines)


def test_idle_schedule_says_she_is_waiting(db, tmp_path):
    check_id = db.add_check("weight", "What is your weight?", "daily", "08:00", None, "weight", None)
    tomorrow = (datetime.now().astimezone() + timedelta(days=1)).replace(hour=7, minute=0, second=0, microsecond=0)
    created = tomorrow.replace(hour=6).isoformat(timespec="seconds")
    db.execute("UPDATE checks SET created_at = ? WHERE id = ?", (created, check_id))
    now = tomorrow.replace(hour=7, minute=30)
    line = Scheduler(db, None, tmp_path).report(now)
    assert line.startswith("schedule")
    assert "weight" in line
    assert "nothing to say" in line
    assert "07:30" in line
