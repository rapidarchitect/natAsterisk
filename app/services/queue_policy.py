from __future__ import annotations

import time
from dataclasses import dataclass, field

from app.services.asterisk_ari import AriClient, get_ari
from app.services.presence import PresenceManager, get_presence


@dataclass
class QueueCall:
    queue_id: str
    session_id: str
    caller_name: str
    caller_number: str
    state: str  # waiting|ringing|talking
    enqueued_at: float
    agent: str | None = None


@dataclass
class QueuePolicy:
    _calls: dict[str, QueueCall] = field(default_factory=dict)
    _members: dict[str, list[str]] = field(
        default_factory=lambda: {"support": ["801", "802"]}
    )
    _modes: dict[str, str] = field(
        default_factory=lambda: {"support": "parallel"}
    )

    def set_queue(self, name: str, members: list[str], mode: str = "parallel") -> None:
        self._members[name] = members
        self._modes[name] = mode

    def list_rows(self) -> list[dict]:
        now = time.time()
        rank = {"waiting": 1, "ringing": 2, "talking": 3}
        by_session: dict[str, QueueCall] = {}
        for call in self._calls.values():
            prev = by_session.get(call.session_id)
            if prev is None or rank[call.state] >= rank[prev.state]:
                by_session[call.session_id] = call
        rows = []
        for call in by_session.values():
            rows.append(
                {
                    "queue_id": call.queue_id,
                    "wait_secs": int(now - call.enqueued_at),
                    "caller_name": call.caller_name,
                    "caller_number": call.caller_number,
                    "session_id": call.session_id,
                    "state": call.state,
                }
            )
        return rows

    def enqueue(
        self,
        queue_id: str,
        session_id: str,
        caller_name: str = "",
        caller_number: str = "",
    ) -> QueueCall:
        call = QueueCall(
            queue_id=queue_id,
            session_id=session_id,
            caller_name=caller_name or "Unknown",
            caller_number=caller_number or "",
            state="waiting",
            enqueued_at=time.time(),
        )
        self._calls[session_id] = call
        return call

    def dequeue(self, session_id: str) -> None:
        self._calls.pop(session_id, None)

    async def offer_agent(
        self,
        queue_id: str,
        session_id: str,
        *,
        presence: PresenceManager | None = None,
        ari: AriClient | None = None,
    ) -> str | None:
        presence = presence or get_presence()
        ari = ari or get_ari()
        members = self._members.get(queue_id, [])
        mode = self._modes.get(queue_id, "parallel")
        call = self._calls.get(session_id)
        if not call:
            return None

        # Break / non-idle filter
        eligible = [m for m in members if presence.queue_eligible(m)]
        if not eligible:
            return None

        if mode == "longest_idle":
            winner = presence.pick_longest_idle(eligible)
            targets = [winner] if winner else []
        elif mode == "sequential":
            targets = eligible[:1]
        else:  # parallel / ringall
            targets = eligible

        call.state = "ringing"
        for ext in targets:
            if not ext:
                continue
            try:
                await ari.originate(
                    f"PJSIP/{ext}",
                    app="national-agent",
                    caller_id=f'"{call.caller_name}" <{call.caller_number}>',
                    variables={"QUEUE_ID": queue_id, "SESSION_ID": session_id},
                    timeout=20,
                )
                call.agent = ext
                return ext
            except Exception:
                continue
        return None

    async def take(
        self,
        session_id: str,
        target_extension: str,
        *,
        ari: AriClient | None = None,
        auto_answer: bool = True,
    ) -> dict:
        ari = ari or get_ari()
        call = self._calls.get(session_id)
        if not call:
            raise KeyError("queue call not found")
        caller_id = "HUD-AUTO" if auto_answer else f'"{call.caller_name}" <{call.caller_number}>'
        originated = await ari.originate(
            f"PJSIP/{target_extension}",
            app="national-agent",
            caller_id=caller_id,
            variables={"QUEUE_ID": call.queue_id, "SESSION_ID": session_id},
            timeout=25,
        )
        call.state = "talking"
        call.agent = target_extension
        return {
            "session_id": session_id,
            "source": "queue",
            "target_extension": target_extension,
            "auto_answer": auto_answer,
            "channel_id": originated["id"],
        }


_queues = QueuePolicy()


def get_queue_policy() -> QueuePolicy:
    return _queues
