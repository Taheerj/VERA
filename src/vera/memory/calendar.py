from __future__ import annotations

from datetime import datetime, timedelta

STATUSES = ("expected", "happened", "skipped")


def clock_line(moment: datetime) -> str:
    return f"Local time: {moment.strftime('%A %d %B %Y, %H:%M')}."


def parse_day(text: str, moment: datetime):
    cleaned = " ".join(str(text or "").split()).lower()
    if cleaned in {"", "today"}:
        return moment.date()
    if cleaned == "tomorrow":
        return moment.date() + timedelta(days=1)
    if cleaned == "yesterday":
        return moment.date() - timedelta(days=1)
    return datetime.fromisoformat(cleaned).date()


def parse_clock(text: str | None) -> str | None:
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return None
    hour, minute = (int(part) for part in cleaned.split(":", 1))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("time")
    return f"{hour:02d}:{minute:02d}"


def describe(db, moment: datetime) -> str:
    start = (moment.date() - timedelta(days=7)).isoformat()
    end = (moment.date() + timedelta(days=2)).isoformat()
    rows = db.calendar_between(start, end)
    if not rows:
        return "Calendar: nothing written down."
    today = moment.date().isoformat()
    clock = moment.strftime("%H:%M")
    lines = ["Calendar:"]
    for row in rows:
        when = row["time_local"] or "all day"
        mark = ""
        if row["status"] == "expected":
            if row["day"] < today or (row["day"] == today and row["time_local"] and row["time_local"] <= clock):
                mark = " — should have happened by now, and you do not know if it did"
            elif row["day"] == today:
                mark = " — still ahead today"
        note = f" ({row['note']})" if row["note"] else ""
        lines.append(f"- {row['id']}. {row['day']} {when}: {row['title']} [{row['status']}]{note}{mark}")
    return "\n".join(lines)
