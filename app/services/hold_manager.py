from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field

from app.services.asterisk_ari import AriClient, get_ari


@dataclass
class HoldSlot:
    hold_id: str
    holder: str
    session_id: str
    channel_id: str
    bridge_id: str | None
    caller_name: str
    caller_number: str
    held_at: float


@dataclass
class HoldManager:
    """Personal multi-call hold with agent detach + MOH on far leg."""

    _by_holder: dict[str, list[HoldSlot]] = field(default_factory=dict)
    _by_id: dict[str, HoldSlot] = field(default_factory=dict)

    def list_for(self, extension: str) -> list[dict]:
        now = time.time()
        rows = []
        for slot in self._by_holder.get(extension, []):
            rows.append(
                {
                    "hold_id": slot.hold_id,
                    "held_secs": int(now - slot.held_at),
                    "holder": slot.holder,
                    "caller_name": slot.caller_name,
                    "caller_number": slot.caller_number,
                    "session_id": slot.session_id,
                }
            )
        return rows

    def get(self, hold_id: str) -> HoldSlot | None:
        return self._by_id.get(hold_id)

    async def hold(
        self,
        *,
        holder: str,
        session_id: str,
        far_channel_id: str,
        caller_name: str = "",
        caller_number: str = "",
        agent_channel_id: str | None = None,
        ari: AriClient | None = None,
        wait_ready_ms: int = 800,
    ) -> HoldSlot:
        ari = ari or get_ari()
        bridge = await ari.create_bridge(name=f"hold-{holder}-{session_id[:8]}")
        bridge_id = bridge["id"]
        await ari.add_to_bridge(bridge_id, far_channel_id)
        await ari.start_moh(bridge_id, "national")
        if agent_channel_id:
            try:
                await ari.hangup(agent_channel_id)
            except Exception:
                pass

        slot = HoldSlot(
            hold_id=str(uuid.uuid4()),
            holder=holder,
            session_id=session_id,
            channel_id=far_channel_id,
            bridge_id=bridge_id,
            caller_name=caller_name or "Unknown",
            caller_number=caller_number or "",
            held_at=time.time(),
        )
        # Simulate readiness window used by HUD 409 semantics
        deadline = time.time() + (wait_ready_ms / 1000.0)
        while time.time() < deadline and slot.bridge_id is None:
            await _sleep(0.05)
        if not slot.bridge_id:
            raise HoldNotReady("hold slot not ready")

        self._by_id[slot.hold_id] = slot
        self._by_holder.setdefault(holder, []).append(slot)
        return slot

    async def answer(
        self,
        hold_id: str,
        target_extension: str,
        *,
        ari: AriClient | None = None,
        auto_answer: bool = True,
    ) -> dict:
        ari = ari or get_ari()
        slot = self._by_id.get(hold_id)
        if not slot:
            raise KeyError("hold not found")
        if slot.holder != target_extension and True:
            # take/assign may move to another extension; ownership checked by API
            pass

        caller_id = "HUD-AUTO" if auto_answer else f'"{slot.caller_name}" <{slot.caller_number}>'
        originated = await ari.originate(
            f"PJSIP/{target_extension}",
            app="national-agent",
            caller_id=caller_id,
            variables={"HOLD_ID": hold_id, "SESSION_ID": slot.session_id},
            timeout=25,
        )
        agent_chan = originated["id"]
        if slot.bridge_id:
            await ari.stop_moh(slot.bridge_id)
            await ari.add_to_bridge(slot.bridge_id, agent_chan)
        self._remove(slot)
        return {"session_id": slot.session_id, "channel_id": agent_chan, "auto_answer": auto_answer}

    def _remove(self, slot: HoldSlot) -> None:
        self._by_id.pop(slot.hold_id, None)
        holds = self._by_holder.get(slot.holder, [])
        self._by_holder[slot.holder] = [h for h in holds if h.hold_id != slot.hold_id]


class HoldNotReady(Exception):
    pass


async def _sleep(seconds: float) -> None:
    import asyncio

    await asyncio.sleep(seconds)


_hold = HoldManager()


def get_hold_manager() -> HoldManager:
    return _hold
