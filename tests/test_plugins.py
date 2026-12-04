import os

from vera.tools.author import run_harness

GOOD = '''
TOOL = {"name": "ping", "description": "Say ping", "parameters": {"type": "object", "properties": {}}}

def run(args, db):
    return {"text": "ping"}

def test(db):
    result = run({}, db)
    if result.get("text") != "ping":
        raise AssertionError(result)
'''

BAD = '''
TOOL = {"name": "bad", "description": "Fails", "parameters": {"type": "object", "properties": {}}}

def run(args, db):
    return {"text": "no"}

def test(db):
    raise RuntimeError("nope")
'''


def test_harness_accepts_and_rejects(tmp_path):
    good = tmp_path / "ping.py"
    bad = tmp_path / "bad.py"
    good.write_text(GOOD)
    bad.write_text(BAD)
    assert run_harness(good) == (True, "")
    passed, detail = run_harness(bad)
    assert passed is False
    assert "nope" in detail


def test_failed_tool_does_not_restart(db, registry, tmp_path):
    result = registry.call("write_tool", {"name": "bad", "source": BAD})
    assert "restart" not in result
    assert "failed" in result["text"].lower()
    assert not (tmp_path / "plugins" / "bad.py").exists()


def test_passing_tool_is_saved_and_can_run(db, registry, tmp_path):
    os.environ["VERA_NO_RESTART"] = "1"
    try:
        result = registry.call(
            "write_tool",
            {
                "name": "ping",
                "source": GOOD,
                "check_name": "evening calories",
                "time_local": "20:00",
            },
        )
    finally:
        os.environ.pop("VERA_NO_RESTART", None)
    assert result["restart"] is False
    assert (tmp_path / "plugins" / "ping.py").exists()
    rows = db.query("SELECT enabled FROM plugins WHERE name = 'ping'")
    assert rows[0]["enabled"] == 1
    check = db.active_checks()[0]
    assert check["tool_name"] == "ping"


def test_scheduler_runs_plugin_without_killing_the_process(db, tmp_path):
    from datetime import datetime, timedelta

    from vera.cognition.scheduler import Scheduler

    path = tmp_path / "ping.py"
    path.write_text(GOOD)
    db.upsert_plugin("ping", str(path), "abc", "2026-12-01T00:00:00+00:00")
    check_id = db.add_check("evening calories", "Total please", "daily", "08:00", None, None, "ping")
    yesterday = (datetime.now().astimezone() - timedelta(days=1)).isoformat(timespec="seconds")
    db.execute("UPDATE checks SET created_at = ? WHERE id = ?", (yesterday, check_id))
    now = datetime.now().astimezone().replace(hour=21, minute=0, second=0, microsecond=0)

    class Mouth:
        def __init__(self):
            self.lines = []

        def speak(self, text):
            self.lines.append(text)

    mouth = Mouth()
    spoken = Scheduler(db, mouth, tmp_path).tick(now)
    assert spoken == ["ping"]
