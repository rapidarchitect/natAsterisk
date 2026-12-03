from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo


@dataclass
class CalendarRule:
    kind: str  # date|date_range|weekdays
    time_start: str | None = None  # HH:MM
    time_end: str | None = None
    date: str | None = None  # YYYY-MM-DD
    date_start: str | None = None
    date_end: str | None = None
    weekdays: list[int] = field(default_factory=list)  # 0=Mon .. 6=Sun
    destination: str = "continue"


@dataclass
class Calendar:
    calendar_id: str
    timezone: str = "UTC"
    rules: list[CalendarRule] = field(default_factory=list)


def _parse_hhmm(value: str) -> tuple[int, int]:
    h, m = value.split(":")
    return int(h), int(m)


def evaluate(calendar: Calendar, when: datetime | None = None) -> str:
    """Return destination string for the first matching rule, else 'continue'."""
    tz = ZoneInfo(calendar.timezone)
    now = (when or datetime.now(tz)).astimezone(tz)
    for rule in calendar.rules:
        if rule.kind == "date" and rule.date:
            if now.strftime("%Y-%m-%d") != rule.date:
                continue
        elif rule.kind == "date_range" and rule.date_start and rule.date_end:
            d = now.strftime("%Y-%m-%d")
            if not (rule.date_start <= d <= rule.date_end):
                continue
        elif rule.kind == "weekdays":
            if now.weekday() not in rule.weekdays:
                continue
        else:
            continue

        if rule.time_start and rule.time_end:
            sh, sm = _parse_hhmm(rule.time_start)
            eh, em = _parse_hhmm(rule.time_end)
            minutes = now.hour * 60 + now.minute
            if not (sh * 60 + sm <= minutes <= eh * 60 + em):
                continue
        return rule.destination
    return "continue"
