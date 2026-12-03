from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.services.calendar import Calendar, CalendarRule, evaluate


@dataclass
class Keypress:
    digit: str
    dest_type: str
    dest: str


@dataclass
class SequenceStep:
    kind: str  # play|calendar_jump|queue|forward|jump
    file: str | None = None
    listen: bool = False
    calendar_id: str | None = None
    queue: str | None = None
    dest: str | None = None
    max_wait_secs: int | None = None
    continue_after: bool = False
    resume_index: int | None = None


@dataclass
class IvrScript:
    name: str
    sequence: list[SequenceStep] = field(default_factory=list)
    keypresses: list[Keypress] = field(default_factory=list)
    calendars: dict[str, Calendar] = field(default_factory=dict)


class IvrEngine:
    def __init__(self) -> None:
        self._scripts: dict[str, IvrScript] = {}

    def load_toml(self, path: Path) -> IvrScript:
        data = tomllib.loads(path.read_text())
        return self.load_dict(path.stem, data)

    def load_dict(self, name: str, data: dict[str, Any]) -> IvrScript:
        sequence: list[SequenceStep] = []
        for step in data.get("sequence", []):
            sequence.append(
                SequenceStep(
                    kind=step.get("type") or step.get("kind") or "play",
                    file=step.get("file"),
                    listen=bool(step.get("listen", False)),
                    calendar_id=step.get("calendar_id") or step.get("calendar_name"),
                    queue=step.get("queue"),
                    dest=step.get("dest"),
                    max_wait_secs=step.get("max_wait_secs"),
                    continue_after=bool(step.get("continue_after", False)),
                    resume_index=step.get("resume_index"),
                )
            )
        keypresses: list[Keypress] = []
        for kp in data.get("keypresses", []):
            dest_type = kp.get("dest_type")
            dest = kp.get("dest")
            if not dest_type or dest is None:
                raise ValueError(f"keypress missing dest_type/dest: {kp}")
            keypresses.append(
                Keypress(digit=str(kp.get("digit") or kp.get("key")), dest_type=dest_type, dest=str(dest))
            )
        calendars: dict[str, Calendar] = {}
        for cid, cdata in (data.get("calendars") or {}).items():
            rules = [
                CalendarRule(
                    kind=r["kind"],
                    time_start=r.get("time_start"),
                    time_end=r.get("time_end"),
                    date=r.get("date"),
                    date_start=r.get("date_start"),
                    date_end=r.get("date_end"),
                    weekdays=list(r.get("weekdays") or []),
                    destination=r.get("destination", "continue"),
                )
                for r in cdata.get("rules", [])
            ]
            calendars[cid] = Calendar(
                calendar_id=cid, timezone=cdata.get("timezone", "UTC"), rules=rules
            )

        script = IvrScript(name=name, sequence=sequence, keypresses=keypresses, calendars=calendars)
        self._scripts[name] = script
        return script

    def get(self, name: str) -> IvrScript | None:
        return self._scripts.get(name)

    def resolve_keypress(self, script: IvrScript, digit: str) -> Keypress | None:
        for kp in script.keypresses:
            if kp.digit == digit:
                return kp
        return None

    def eval_calendar(self, script: IvrScript, calendar_id: str) -> str:
        cal = script.calendars.get(calendar_id)
        if not cal:
            return "continue"
        return evaluate(cal)


_ivr = IvrEngine()


def get_ivr_engine() -> IvrEngine:
    return _ivr
