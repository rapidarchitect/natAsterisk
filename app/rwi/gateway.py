from __future__ import annotations

import asyncio
import json
import logging
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query

from app.security import parse_rwi_tokens
from app.services.asterisk_ari import get_ari
from app.services.hold_manager import get_hold_manager
from app.services.park_overlay import get_park_overlay
from app.services.queue_policy import get_queue_policy
from app.settings import get_settings

logger = logging.getLogger(__name__)
router = APIRouter(tags=["rwi"])


class RwiSession:
    def __init__(self, ws: WebSocket, scopes: set[str]) -> None:
        self.ws = ws
        self.scopes = scopes
        self.subscriptions: set[str] = set()

    async def send(self, event: str, payload: dict[str, Any], action_id: str | None = None) -> None:
        body = {"event": event, **payload}
        if action_id:
            body["action_id"] = action_id
        await self.ws.send_text(json.dumps(body))


async def _complete(session: RwiSession, action_id: str, result: dict[str, Any] | None = None) -> None:
    await session.send("command_completed", {"result": result or {}}, action_id=action_id)


async def _fail(session: RwiSession, action_id: str, message: str) -> None:
    await session.send("command_failed", {"error": message}, action_id=action_id)


async def handle_command(session: RwiSession, msg: dict[str, Any]) -> None:
    action = msg.get("action") or msg.get("command")
    action_id = msg.get("action_id") or str(uuid4())
    params = msg.get("params") or msg.get("data") or {}
    ari = get_ari()

    try:
        if action == "session.subscribe":
            session.subscriptions.add(params.get("context", "*"))
            await _complete(session, action_id, {"subscribed": True})
        elif action == "session.unsubscribe":
            session.subscriptions.discard(params.get("context", "*"))
            await _complete(session, action_id)
        elif action == "session.list_calls":
            channels = []
            try:
                channels = await ari.list_channels()
            except Exception:
                channels = []
            await _complete(session, action_id, {"calls": channels})
        elif action == "call.originate":
            endpoint = params["endpoint"]
            originated = await ari.originate(
                endpoint,
                app="national-rwi",
                caller_id=params.get("caller_id"),
                variables=params.get("variables"),
            )
            await _complete(session, action_id, {"channel": originated})
            await session.send("call.incoming", {"channel": originated})
        elif action == "call.answer":
            await ari.answer(params["channel_id"])
            await _complete(session, action_id)
            await session.send("call.state", {"channel_id": params["channel_id"], "state": "answered"})
        elif action == "call.hangup":
            await ari.hangup(params["channel_id"])
            await _complete(session, action_id)
            await session.send("call.hangup", {"channel_id": params["channel_id"]})
        elif action == "call.bridge":
            bridge = await ari.create_bridge()
            for ch in params.get("channels", []):
                await ari.add_to_bridge(bridge["id"], ch)
            await _complete(session, action_id, {"bridge_id": bridge["id"]})
        elif action == "call.transfer":
            await ari.redirect(params["channel_id"], params["endpoint"])
            await _complete(session, action_id)
        elif action == "call.hold":
            slot = await get_hold_manager().hold(
                holder=params.get("holder", "system"),
                session_id=params.get("session_id", str(uuid4())),
                far_channel_id=params["channel_id"],
                caller_name=params.get("caller_name", ""),
                caller_number=params.get("caller_number", ""),
            )
            await _complete(session, action_id, {"hold_id": slot.hold_id})
        elif action == "call.park":
            meta = await get_park_overlay().park(
                parker=params.get("parker", "system"),
                session_id=params.get("session_id", str(uuid4())),
                far_channel_id=params["channel_id"],
            )
            await _complete(session, action_id, {"orbit": meta.orbit})
        elif action == "call.park_retrieve":
            result = await get_park_overlay().retrieve(
                orbit=params.get("orbit"),
                target_extension=params["extension"],
            )
            await _complete(session, action_id, result)
        elif action == "queue.enqueue":
            call = get_queue_policy().enqueue(
                params["queue_id"],
                params.get("session_id", str(uuid4())),
                params.get("caller_name", ""),
                params.get("caller_number", ""),
            )
            await _complete(session, action_id, {"session_id": call.session_id})
        elif action == "queue.dequeue":
            get_queue_policy().dequeue(params["session_id"])
            await _complete(session, action_id)
        elif action == "queue.assign_agent":
            result = await get_queue_policy().take(params["session_id"], params["extension"])
            await _complete(session, action_id, result)
        elif action in {
            "conference.create",
            "conference.add",
            "conference.remove",
            "conference.mute",
            "conference.destroy",
        }:
            await _complete(session, action_id, {"conference": action, "params": params})
        else:
            await _fail(session, action_id, f"unknown or deferred action: {action}")
    except Exception as exc:
        logger.exception("RWI action failed: %s", action)
        await _fail(session, action_id, str(exc))


@router.websocket("/rwi/v1")
async def rwi_ws(websocket: WebSocket, token: str | None = Query(default=None)):
    settings = get_settings()
    auth = websocket.headers.get("authorization", "")
    raw = token
    if not raw and auth.lower().startswith("bearer "):
        raw = auth.split(" ", 1)[1].strip()
    tokens = parse_rwi_tokens(settings)
    if not raw or raw not in tokens:
        await websocket.close(code=4401)
        return

    await websocket.accept()
    session = RwiSession(websocket, tokens[raw])
    await session.send("session.welcome", {"version": "v1", "scopes": sorted(session.scopes)})
    try:
        while True:
            data = await websocket.receive_text()
            try:
                msg = json.loads(data)
            except json.JSONDecodeError:
                await session.send("command_failed", {"error": "invalid json"})
                continue
            await handle_command(session, msg)
    except WebSocketDisconnect:
        return
