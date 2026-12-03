from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import PresenceState, UnavailableInterval

ONLINE_STATUSES = {"idle", "in_call", "on_hold"}
AWAY_DETAILS = {"lunch", "break", "away", "outbound"}


@dataclass
class PresenceSnapshot:
    identity: str
    status: str = "offline"
    note: str | None = None
    break_since: int | None = None
    idle_since: int | None = None
    last_call_end: int | None = None
    sip_registered: bool = False
    session_id: str | None = None
    call_direction: str | None = None
    engaged_did: str | None = None
    call_since: int | None = None


@dataclass
class PresenceManager:
    """In-memory presence with DB mirror."""

    _states: dict[str, PresenceSnapshot] = field(default_factory=dict)
    _open_breaks: dict[str, int] = field(default_factory=dict)

    def ensure(self, identity: str) -> PresenceSnapshot:
        if identity not in self._states:
            self._states[identity] = PresenceSnapshot(identity=identity, idle_since=int(time.time()))
        return self._states[identity]

    def get(self, identity: str) -> PresenceSnapshot:
        return self.ensure(identity)

    def set_registered(self, identity: str, registered: bool) -> None:
        snap = self.ensure(identity)
        snap.sip_registered = registered

    def set_call(
        self,
        identity: str,
        *,
        session_id: str | None,
        direction: str | None = None,
        engaged_did: str | None = None,
        on_hold: bool = False,
    ) -> None:
        snap = self.ensure(identity)
        if session_id is None:
            snap.session_id = None
            snap.call_direction = None
            snap.engaged_did = None
            snap.call_since = None
            if snap.status in {"in_call", "on_hold"}:
                snap.status = "idle"
                snap.idle_since = int(time.time())
                snap.last_call_end = snap.idle_since
            return
        snap.session_id = session_id
        snap.call_direction = direction
        snap.engaged_did = engaged_did
        snap.call_since = snap.call_since or int(time.time())
        snap.status = "on_hold" if on_hold else "in_call"
        snap.idle_since = None

    async def set_presence(
        self, session: AsyncSession, identity: str, status: str, note: str | None = None
    ) -> PresenceSnapshot:
        """Map HUD dropdown → stored presence (Online→idle, Custom note ≤8)."""
        snap = self.ensure(identity)
        raw = status.strip().lower()
        if raw == "online":
            raw = "idle"
        if raw == "custom":
            raw = (note or "custom")[:8]
            note = raw

        now = int(time.time())
        prev = snap.status

        if raw == "idle":
            snap.status = "idle"
            snap.note = None
            snap.break_since = None
            snap.idle_since = snap.idle_since or now
            await self._close_break(session, identity)
        elif raw == "offline":
            snap.status = "offline"
            snap.note = None
            snap.break_since = None
            snap.idle_since = None
            snap.sip_registered = False
            await self._close_break(session, identity)
        else:
            snap.status = raw if raw in AWAY_DETAILS else raw
            snap.note = note[:8] if note else None
            snap.break_since = snap.break_since or now
            snap.idle_since = None
            if raw == "break" and prev != "break":
                await self._open_break(session, identity)

        await self._persist(session, snap)
        return snap

    def queue_eligible(self, identity: str) -> bool:
        snap = self.ensure(identity)
        return snap.status == "idle" and (snap.sip_registered or snap.status != "offline")

    def online_for_card(self, identity: str) -> bool:
        snap = self.ensure(identity)
        return snap.sip_registered or snap.status not in {"offline"}

    def card_status(self, identity: str) -> str:
        snap = self.ensure(identity)
        if not self.online_for_card(identity):
            return "offline"
        if snap.session_id and snap.status == "on_hold":
            # Parked/held sessions do not paint agent card as in-call
            return "idle"
        if snap.session_id:
            return "in_call"
        if snap.status in AWAY_DETAILS or snap.status not in ONLINE_STATUSES:
            return "idle" if snap.status == "idle" else snap.status
        return "idle"

    def pick_longest_idle(self, candidates: list[str]) -> str | None:
        eligible = []
        for ext in candidates:
            snap = self.ensure(ext)
            if snap.status != "idle":
                continue
            if not snap.sip_registered and snap.status == "offline":
                continue
            eligible.append((snap.last_call_end or 0, ext))
        if not eligible:
            return None
        eligible.sort(key=lambda t: t[0])
        return eligible[0][1]

    async def _open_break(self, session: AsyncSession, identity: str) -> None:
        if identity in self._open_breaks:
            return
        row = UnavailableInterval(
            identity=identity, started_at=datetime.now(timezone.utc), ended_at=None
        )
        session.add(row)
        await session.flush()
        self._open_breaks[identity] = row.id

    async def _close_break(self, session: AsyncSession, identity: str) -> None:
        break_id = self._open_breaks.pop(identity, None)
        if break_id is None:
            result = await session.execute(
                select(UnavailableInterval).where(
                    UnavailableInterval.identity == identity,
                    UnavailableInterval.ended_at.is_(None),
                )
            )
            row = result.scalar_one_or_none()
        else:
            row = await session.get(UnavailableInterval, break_id)
        if row and row.ended_at is None:
            row.ended_at = datetime.now(timezone.utc)

    async def _persist(self, session: AsyncSession, snap: PresenceSnapshot) -> None:
        row = await session.get(PresenceState, snap.identity)
        if row is None:
            row = PresenceState(identity=snap.identity)
            session.add(row)
        row.status = snap.status
        row.note = snap.note
        row.break_since = snap.break_since
        row.idle_since = snap.idle_since
        row.last_call_end = snap.last_call_end
        await session.commit()


_presence = PresenceManager()


def get_presence() -> PresenceManager:
    return _presence
