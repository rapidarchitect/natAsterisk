from datetime import datetime
from zoneinfo import ZoneInfo

from app.services.calendar import Calendar, CalendarRule, evaluate
from app.services.ivr_engine import IvrEngine


def test_weekday_business_hours():
    cal = Calendar(
        calendar_id="business",
        timezone="UTC",
        rules=[
            CalendarRule(
                kind="weekdays",
                weekdays=[0, 1, 2, 3, 4],
                time_start="09:00",
                time_end="17:00",
                destination="open",
            )
        ],
    )
    monday_noon = datetime(2026, 12, 7, 12, 0, tzinfo=ZoneInfo("UTC"))  # Monday
    assert evaluate(cal, monday_noon) == "open"
    monday_night = datetime(2026, 12, 7, 20, 0, tzinfo=ZoneInfo("UTC"))
    assert evaluate(cal, monday_night) == "continue"


def test_ivr_requires_dest_type():
    eng = IvrEngine()
    try:
        eng.load_dict("bad", {"keypresses": [{"digit": "1", "dest": "x"}]})
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_ivr_keypress_resolve():
    eng = IvrEngine()
    script = eng.load_dict(
        "main",
        {
            "sequence": [{"type": "play", "file": "a"}],
            "keypresses": [{"digit": "1", "dest_type": "queue", "dest": "support"}],
        },
    )
    kp = eng.resolve_keypress(script, "1")
    assert kp is not None
    assert kp.dest_type == "queue"
