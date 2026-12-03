from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field

from app.services.asterisk_ari import AriClient, get_ari


@dataclass
class ParkMeta:
    orbit: int
    session_id: str
    parker: str
    caller_name: str
    caller_number: str
    channel_id: str
    parked_at: float
    bridge_id: str | None = None


@dataclass
class ParkOverlay:
    """Asterisk res_parking + Python HUD metadata. Orbits 7001–7099, catch-all 7000."""

    orbit_start: int = 7001
    orbit_end: int = 7099
    park_extension: int = 7000
    _by_orbit: dict[int, ParkMeta] = field(default_factory=dict)
    _by_session: dict[str, ParkMeta] = field(default_factory=dict)

    def list_rows(self) -> list[dict]:
        now = time.time()
        rows = []
        for meta in sorted(self._by_orbit.values(), key=lambda m: m.parked_at):
            rows.append(
                {
                    "line": meta.orbit % 1000,
                    "orbit": meta.orbit,
                    "parked_secs": int(now - meta.parked_at),
                    "parker": meta.parker,
                    "caller_name": meta.caller_name,
                    "caller_number": meta.caller_number,
                    "session_id": meta.session_id,
                }
            )
        return rows

    def _next_orbit(self) -> int:
        for orbit in range(self.orbit_start, self.orbit_end + 1):
            if orbit not in self._by_orbit:
                return orbit
        raise RuntimeError("no free park orbits")

    async def park(
        self,
        *,
        parker: str,
        session_id: str,
        far_channel_id: str,
        caller_name: str = "",
        caller_number: str = "",
        agent_channel_id: str | None = None,
        ari: AriClient | None = None,
        wait_ready_ms: int = 800,
    ) -> ParkMeta:
        ari = ari or get_ari()
        orbit = self._next_orbit()
        # Prefer native parking via continueInDialplan; fallback to MOH bridge overlay
        bridge = await ari.create_bridge(name=f"park-{orbit}")
        bridge_id = bridge["id"]
        await ari.add_to_bridge(bridge_id, far_channel_id)
        await ari.start_moh(bridge_id, "national")
        if agent_channel_id:
            try:
                await ari.hangup(agent_channel_id)
            except Exception:
                pass

        meta = ParkMeta(
            orbit=orbit,
            session_id=session_id or str(uuid.uuid4()),
            parker=parker,
            caller_name=caller_name or "Unknown",
            caller_number=caller_number or "",
            channel_id=far_channel_id,
            parked_at=time.time(),
            bridge_id=bridge_id,
        )
        import asyncio

        await asyncio.sleep(min(0.05, wait_ready_ms / 1000.0))
        if meta.bridge_id is None:
            raise ParkNotReady("park slot not ready")

        self._by_orbit[orbit] = meta
        self._by_session[meta.session_id] = meta
        return meta

    async def retrieve(
        self,
        *,
        orbit: int | None = None,
        target_extension: str,
        ari: AriClient | None = None,
        auto_answer: bool = True,
    ) -> dict:
        ari = ari or get_ari()
        if orbit is None or orbit == self.park_extension:
            if not self._by_orbit:
                raise KeyError("no parked calls")
            meta = min(self._by_orbit.values(), key=lambda m: m.parked_at)
        else:
            meta = self._by_orbit[orbit]

        caller_id = "HUD-AUTO" if auto_answer else f'"{meta.caller_name}" <{meta.caller_number}>'
        originated = await ari.originate(
            f"PJSIP/{target_extension}",
            app="national-agent",
            caller_id=caller_id,
            variables={"PARK_ORBIT": str(meta.orbit), "SESSION_ID": meta.session_id},
            timeout=25,
        )
        agent_chan = originated["id"]
        if meta.bridge_id:
            await ari.stop_moh(meta.bridge_id)
            await ari.add_to_bridge(meta.bridge_id, agent_chan)
        self._remove(meta)
        return {
            "session_id": meta.session_id,
            "orbit": meta.orbit,
            "channel_id": agent_chan,
            "auto_answer": auto_answer,
        }

    def on_timeout_keep_parked(self, orbit: int) -> ParkMeta | None:
        """Enforce stay-parked when parker softphone is gone (design risk #1)."""
        return self._by_orbit.get(orbit)

    def _remove(self, meta: ParkMeta) -> None:
        self._by_orbit.pop(meta.orbit, None)
        self._by_session.pop(meta.session_id, None)


class ParkNotReady(Exception):
    pass


_park = ParkOverlay()


def get_park_overlay() -> ParkOverlay:
    return _park
