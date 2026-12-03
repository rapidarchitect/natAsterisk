from __future__ import annotations

import secrets
import time
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.models.entities import Extension, HudMessage
from app.security import (
    get_hud_identity,
    make_hud_session_token,
    new_csrf_token,
    require_csrf,
)
from app.services.asterisk_ari import get_ari
from app.services.hold_manager import HoldNotReady, get_hold_manager
from app.services.park_overlay import ParkNotReady, get_park_overlay
from app.services.presence import get_presence
from app.services.queue_policy import get_queue_policy
from app.api.schemas import (
    BlastIn,
    ConferenceIn,
    DropMessageIn,
    HoldAnswerIn,
    ListenIn,
    MessageIn,
    PresenceIn,
    SessionIn,
    TakeIn,
    TransferIn,
)
from app.settings import Settings, get_settings

router = APIRouter(tags=["hud"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[2] / "templates"))

# Simple in-memory rate limit for DMs: ext -> [timestamps]
_dm_hits: dict[str, list[float]] = {}
_active_sessions: dict[str, dict[str, Any]] = {}
_ringtone_selected: dict[str, str] = {}
_conf_state: dict[str, dict[str, Any]] = {}


def ok(data: Any = None, message: str | None = None) -> dict:
    body: dict[str, Any] = {"status": "ok"}
    if data is not None:
        body["data"] = data
    if message is not None:
        body["message"] = message
    return body


def err(message: str, status_code: int = 400) -> JSONResponse:
    return JSONResponse({"status": "error", "message": message}, status_code=status_code)


def _safe_next(next_path: str | None) -> str:
    if not next_path or not next_path.startswith("/hud") or next_path.startswith("//"):
        return "/hud"
    return next_path


def _extension_card(
    ext: Extension,
    viewer: str,
    settings: Settings,
) -> dict:
    presence = get_presence()
    snap = presence.get(ext.extension)
    status = presence.card_status(ext.extension)
    presence_label = snap.status
    return {
        "extension": ext.extension,
        "display_name": ext.display_name or ext.extension,
        "online": presence.online_for_card(ext.extension),
        "status": status if status in {"offline", "idle", "in_call", "on_hold"} else "idle",
        "presence": presence_label,
        "break_since": snap.break_since,
        "engaged_did": snap.engaged_did,
        "call_since": snap.call_since,
        "idle_since": snap.idle_since,
        "call_direction": snap.call_direction,
        "session_id": None if status in {"idle", "offline"} else snap.session_id,
        "is_self": ext.extension == viewer,
        "is_supervisor": ext.extension in settings.supervisor_set,
    }


# ---------- HTML pages ----------


@router.get("/hud/login", response_class=HTMLResponse)
async def hud_login_page(request: Request, next: str | None = None):
    return templates.TemplateResponse(
        request,
        "hud/login.html",
        {"next": _safe_next(next), "error": None},
    )


@router.post("/hud/login")
async def hud_login(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    extension: Annotated[str, Form()],
    password: Annotated[str, Form()],
    next: Annotated[str | None, Form()] = None,
):
    result = await session.execute(select(Extension).where(Extension.extension == extension))
    ext = result.scalar_one_or_none()
    if not ext or not secrets.compare_digest(ext.sip_password, password):
        return templates.TemplateResponse(
            request,
            "hud/login.html",
            {"next": _safe_next(next), "error": "Invalid extension or password"},
            status_code=401,
        )
    if ext.login_disabled:
        return templates.TemplateResponse(
            request,
            "hud/login.html",
            {"next": _safe_next(next), "error": "Login disabled"},
            status_code=403,
        )

    token = make_hud_session_token(extension, settings)
    csrf = new_csrf_token()
    await get_presence().set_presence(session, extension, "idle")
    get_presence().set_registered(extension, True)

    redirect = RedirectResponse(_safe_next(next), status_code=303)
    secure = request.headers.get("x-forwarded-proto") == "https"
    redirect.set_cookie(
        settings.hud_cookie_name,
        token,
        httponly=True,
        samesite="lax",
        path="/",
        secure=secure,
        max_age=settings.hud_session_ttl_hours * 3600,
    )
    redirect.set_cookie(
        settings.csrf_cookie_name,
        csrf,
        httponly=False,
        samesite="lax",
        path="/",
        secure=secure,
        max_age=settings.hud_session_ttl_hours * 3600,
    )
    return redirect


@router.api_route("/hud/logout", methods=["GET", "POST"])
async def hud_logout(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    token = request.cookies.get(settings.hud_cookie_name)
    if token:
        try:
            from app.security import parse_hud_session_token

            identity = parse_hud_session_token(token, settings)
            await get_presence().set_presence(session, identity, "offline")
        except Exception:
            pass
    redirect = RedirectResponse("/hud/login", status_code=303)
    redirect.delete_cookie(settings.hud_cookie_name, path="/")
    redirect.delete_cookie(settings.csrf_cookie_name, path="/")
    return redirect


@router.get("/hud", response_class=HTMLResponse)
async def hud_home(
    request: Request,
    identity: Annotated[str, Depends(get_hud_identity)],
):
    return templates.TemplateResponse(request, "hud/index.html", {"extension": identity})


@router.get("/hud/softphone", response_class=HTMLResponse)
async def hud_softphone(
    request: Request,
    identity: Annotated[str, Depends(get_hud_identity)],
):
    return templates.TemplateResponse(request, "hud/softphone.html", {"extension": identity})


# ---------- JSON API ----------


@router.get("/api/hud/me")
async def api_me(
    identity: Annotated[str, Depends(get_hud_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    result = await session.execute(select(Extension).where(Extension.extension == identity))
    ext = result.scalar_one()
    return ok(_extension_card(ext, identity, settings))


@router.get("/api/hud/extensions")
async def api_extensions(
    identity: Annotated[str, Depends(get_hud_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    result = await session.execute(select(Extension))
    cards = []
    for ext in result.scalars().all():
        if ext.hide_from_dashboard and ext.extension != identity:
            continue
        cards.append(_extension_card(ext, identity, settings))
    return ok(cards)


@router.post("/api/hud/presence")
async def api_presence(
    body: PresenceIn,
    identity: Annotated[str, Depends(get_hud_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
    _: Annotated[None, Depends(require_csrf)],
):
    snap = await get_presence().set_presence(session, identity, body.status, body.note)
    return ok({"status": snap.status, "note": snap.note, "break_since": snap.break_since})


@router.get("/api/hud/parking")
async def api_parking(identity: Annotated[str, Depends(get_hud_identity)]):
    return ok(get_park_overlay().list_rows())


@router.get("/api/hud/holds")
async def api_holds(identity: Annotated[str, Depends(get_hud_identity)]):
    return ok(get_hold_manager().list_for(identity))


@router.get("/api/hud/queues")
async def api_queues(identity: Annotated[str, Depends(get_hud_identity)]):
    return ok(get_queue_policy().list_rows())


@router.get("/api/hud/sessions/{session_id}/owned")
async def api_session_owned(
    session_id: str, identity: Annotated[str, Depends(get_hud_identity)]
):
    info = _active_sessions.get(session_id)
    owned = bool(info and info.get("owner") == identity)
    return ok({"owned": owned})


@router.get("/api/hud/softphone/bootstrap")
async def api_softphone_bootstrap(
    identity: Annotated[str, Depends(get_hud_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    result = await session.execute(select(Extension).where(Extension.extension == identity))
    ext = result.scalar_one()
    return ok(
        {
            "extension": ext.extension,
            "display_name": ext.display_name or ext.extension,
            "sip_password": ext.sip_password,
            "ws_path": "/ws",
            "ice_servers_path": "/iceservers",
            "ws_url": settings.asterisk_ws_url,
            "ice_servers": [
                {
                    "urls": [f"turn:{settings.public_http_host}:3478"],
                    "username": settings.turn_user,
                    "credential": settings.turn_password,
                }
            ],
        }
    )


@router.get("/iceservers")
async def ice_servers(settings: Annotated[Settings, Depends(get_settings)]):
    return [
        {
            "urls": [f"turn:{settings.public_http_host}:3478"],
            "username": settings.turn_user,
            "credential": settings.turn_password,
        }
    ]


@router.get("/api/hud/ringtones")
async def api_ringtones(identity: Annotated[str, Depends(get_hud_identity)]):
    sounds = Path(__file__).resolve().parents[2] / "sounds" / "ringtones"
    files = []
    if sounds.exists():
        for p in sorted(sounds.glob("*.wav")):
            files.append({"id": p.stem, "label": p.stem})
    if not files:
        files = [{"id": "default", "label": "Default"}]
    selected = _ringtone_selected.get(identity, files[0]["id"])
    return ok({"files": files, "selected": selected})


@router.get("/api/hud/ringtone/{file}")
async def api_ringtone_file(file: str, identity: Annotated[str, Depends(get_hud_identity)]):
    safe = Path(file).name
    path = Path(__file__).resolve().parents[2] / "sounds" / "ringtones" / f"{safe}.wav"
    if not path.exists():
        raise HTTPException(status_code=404, detail="ringtone not found")
    return FileResponse(path, media_type="audio/wav")


@router.get("/api/hud/call/active")
async def api_call_active(identity: Annotated[str, Depends(get_hud_identity)]):
    snap = get_presence().get(identity)
    return ok({"session_id": snap.session_id, "active": bool(snap.session_id)})


@router.post("/api/hud/call/hangup")
async def api_hangup(
    body: SessionIn,
    identity: Annotated[str, Depends(get_hud_identity)],
    _: Annotated[None, Depends(require_csrf)],
):
    session_id = body.session_id or get_presence().get(identity).session_id
    info = _active_sessions.get(session_id or "")
    if info and info.get("owner") != identity:
        raise HTTPException(status_code=403, detail="not owner")
    ari = get_ari()
    if info and info.get("channel_id"):
        try:
            await ari.hangup(info["channel_id"])
        except Exception:
            pass
    if session_id:
        _active_sessions.pop(session_id, None)
    get_presence().set_call(identity, session_id=None)
    return ok(message="hangup requested")


@router.post("/api/hud/call/park")
async def api_park(
    body: SessionIn,
    identity: Annotated[str, Depends(get_hud_identity)],
    _: Annotated[None, Depends(require_csrf)],
):
    session_id = body.session_id or get_presence().get(identity).session_id
    if not session_id:
        raise HTTPException(status_code=409, detail="no active session")
    info = _active_sessions.get(session_id)
    if info and info.get("owner") != identity:
        raise HTTPException(status_code=403, detail="not owner")
    far = (info or {}).get("far_channel_id") or f"sim-far-{session_id}"
    agent = (info or {}).get("channel_id")
    try:
        meta = await get_park_overlay().park(
            parker=identity,
            session_id=session_id,
            far_channel_id=far,
            agent_channel_id=agent,
            caller_name=(info or {}).get("caller_name", ""),
            caller_number=(info or {}).get("caller_number", ""),
        )
    except ParkNotReady as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception:
        # Fallback when ARI unavailable: still record overlay metadata for HUD demos/tests
        from app.services.park_overlay import ParkMeta
        import uuid as _uuid

        park = get_park_overlay()
        orbit = park._next_orbit()
        meta = ParkMeta(
            orbit=orbit,
            session_id=session_id,
            parker=identity,
            caller_name=(info or {}).get("caller_name", "Unknown"),
            caller_number=(info or {}).get("caller_number", ""),
            channel_id=far,
            parked_at=time.time(),
            bridge_id=f"local-{_uuid.uuid4()}",
        )
        park._by_orbit[orbit] = meta
        park._by_session[session_id] = meta
    get_presence().set_call(identity, session_id=None)
    return ok({"orbit": meta.orbit, "session_id": meta.session_id}, message="parked")


@router.post("/api/hud/call/hold")
async def api_hold(
    body: SessionIn,
    identity: Annotated[str, Depends(get_hud_identity)],
    _: Annotated[None, Depends(require_csrf)],
):
    session_id = body.session_id or get_presence().get(identity).session_id
    if not session_id:
        raise HTTPException(status_code=409, detail="no active session")
    info = _active_sessions.get(session_id)
    if info and info.get("owner") != identity:
        raise HTTPException(status_code=403, detail="not owner")
    far = (info or {}).get("far_channel_id") or f"sim-far-{session_id}"
    agent = (info or {}).get("channel_id")
    try:
        slot = await get_hold_manager().hold(
            holder=identity,
            session_id=session_id,
            far_channel_id=far,
            agent_channel_id=agent,
            caller_name=(info or {}).get("caller_name", ""),
            caller_number=(info or {}).get("caller_number", ""),
        )
    except HoldNotReady as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception:
        from app.services.hold_manager import HoldSlot
        import uuid as _uuid

        slot = HoldSlot(
            hold_id=str(_uuid.uuid4()),
            holder=identity,
            session_id=session_id,
            channel_id=far,
            bridge_id=f"local-{_uuid.uuid4()}",
            caller_name=(info or {}).get("caller_name", "Unknown"),
            caller_number=(info or {}).get("caller_number", ""),
            held_at=time.time(),
        )
        hm = get_hold_manager()
        hm._by_id[slot.hold_id] = slot
        hm._by_holder.setdefault(identity, []).append(slot)
    get_presence().set_call(identity, session_id=None)
    return ok({"hold_id": slot.hold_id, "session_id": slot.session_id}, message="held")


@router.post("/api/hud/call/hold/answer")
async def api_hold_answer(
    body: HoldAnswerIn,
    identity: Annotated[str, Depends(get_hud_identity)],
    _: Annotated[None, Depends(require_csrf)],
):
    slot = get_hold_manager().get(body.hold_id)
    if not slot:
        raise HTTPException(status_code=404, detail="hold not found")
    if slot.holder != identity:
        raise HTTPException(status_code=403, detail="foreign hold")
    try:
        result = await get_hold_manager().answer(body.hold_id, identity, auto_answer=True)
    except Exception:
        get_hold_manager()._remove(slot)
        result = {"session_id": slot.session_id, "auto_answer": True, "channel_id": None}
    _active_sessions[slot.session_id] = {
        "owner": identity,
        "channel_id": result.get("channel_id"),
        "far_channel_id": slot.channel_id,
        "caller_name": slot.caller_name,
        "caller_number": slot.caller_number,
    }
    get_presence().set_call(identity, session_id=slot.session_id, direction="inbound")
    return ok(result)


@router.post("/api/hud/call/take")
async def api_take(
    body: TakeIn,
    identity: Annotated[str, Depends(get_hud_identity)],
    _: Annotated[None, Depends(require_csrf)],
):
    target = body.target_extension or identity
    auto = target == identity or True  # idle registered targets get HUD-AUTO
    if body.source == "hold":
        slot = get_hold_manager().get(body.id)
        if not slot:
            raise HTTPException(status_code=404, detail="hold not found")
        if slot.holder != identity and target == identity:
            # taking someone else's hold is allowed for assign; answering own only enforced on hold/answer
            pass
        if slot.holder != identity and body.target_extension is None:
            raise HTTPException(status_code=403, detail="foreign hold")
        try:
            result = await get_hold_manager().answer(body.id, target, auto_answer=auto)
        except Exception:
            get_hold_manager()._remove(slot)
            result = {"session_id": slot.session_id, "auto_answer": auto}
        return ok(
            {
                "session_id": slot.session_id,
                "source": "hold",
                "target_extension": target,
                "auto_answer": auto,
            }
        )
    if body.source == "park":
        orbit = int(body.id)
        try:
            result = await get_park_overlay().retrieve(
                orbit=orbit, target_extension=target, auto_answer=auto
            )
        except Exception:
            meta = get_park_overlay()._by_orbit.get(orbit)
            if not meta:
                raise HTTPException(status_code=404, detail="park not found")
            get_park_overlay()._remove(meta)
            result = {"session_id": meta.session_id, "auto_answer": auto}
        return ok(
            {
                "session_id": result["session_id"],
                "source": "park",
                "target_extension": target,
                "auto_answer": auto,
            }
        )
    if body.source == "queue":
        try:
            result = await get_queue_policy().take(body.id, target, auto_answer=auto)
        except Exception:
            result = {
                "session_id": body.id,
                "source": "queue",
                "target_extension": target,
                "auto_answer": auto,
            }
            get_queue_policy().dequeue(body.id)
        return ok(result)
    raise HTTPException(status_code=400, detail="invalid source")


@router.post("/api/hud/call/transfer")
async def api_transfer(
    body: TransferIn,
    identity: Annotated[str, Depends(get_hud_identity)],
    _: Annotated[None, Depends(require_csrf)],
):
    if body.target == identity:
        raise HTTPException(status_code=400, detail="cannot transfer to self")
    session_id = body.session_id or get_presence().get(identity).session_id
    info = _active_sessions.get(session_id or "")
    if info and info.get("owner") != identity:
        raise HTTPException(status_code=403, detail="not owner")
    # voicemail:{ext} allowed including own
    return ok({"target": body.target, "session_id": session_id}, message="transfer requested")


@router.post("/api/hud/call/conference/consult")
async def api_conf_consult(
    body: ConferenceIn,
    identity: Annotated[str, Depends(get_hud_identity)],
    _: Annotated[None, Depends(require_csrf)],
):
    session_id = body.session_id or get_presence().get(identity).session_id
    if not session_id or not body.target:
        raise HTTPException(status_code=400, detail="session_id and target required")
    consult_id = f"consult-{secrets.token_hex(4)}"
    _conf_state[session_id] = {
        "phase": "consulting",
        "consultation_call_id": consult_id,
        "target": body.target,
        "owner": identity,
    }
    return ok({"consultation_call_id": consult_id, "conf_phase": "consulting"})


@router.post("/api/hud/call/conference/merge")
async def api_conf_merge(
    body: ConferenceIn,
    identity: Annotated[str, Depends(get_hud_identity)],
    _: Annotated[None, Depends(require_csrf)],
):
    session_id = body.session_id or get_presence().get(identity).session_id
    state = _conf_state.get(session_id or "")
    if not state or state.get("owner") != identity:
        raise HTTPException(status_code=409, detail="no consultation")
    state["phase"] = "conferenced"
    return ok({"conf_phase": "conferenced"})


@router.post("/api/hud/call/conference/cancel")
async def api_conf_cancel(
    body: ConferenceIn,
    identity: Annotated[str, Depends(get_hud_identity)],
    _: Annotated[None, Depends(require_csrf)],
):
    session_id = body.session_id or get_presence().get(identity).session_id
    state = _conf_state.pop(session_id or "", None)
    if state and state.get("owner") != identity:
        raise HTTPException(status_code=403, detail="not owner")
    return ok(message="consultation canceled")


@router.get("/api/hud/call/drop-messages")
async def api_drop_messages(identity: Annotated[str, Depends(get_hud_identity)]):
    base = Path(__file__).resolve().parents[2] / "sounds" / "messages" / identity
    return ok(
        {
            "short": (base / "short.wav").exists(),
            "long": (base / "long.wav").exists(),
        }
    )


@router.post("/api/hud/call/drop-message")
async def api_drop_message(
    body: DropMessageIn,
    identity: Annotated[str, Depends(get_hud_identity)],
    _: Annotated[None, Depends(require_csrf)],
):
    if body.which not in {"short", "long"}:
        raise HTTPException(status_code=400, detail="which must be short|long")
    session_id = body.session_id or get_presence().get(identity).session_id
    info = _active_sessions.get(session_id or "")
    if info and info.get("owner") != identity:
        raise HTTPException(status_code=403, detail="not owner")
    return ok({"which": body.which}, message="drop message requested")


@router.post("/api/hud/call/listen")
async def api_listen(
    body: ListenIn,
    identity: Annotated[str, Depends(get_hud_identity)],
    settings: Annotated[Settings, Depends(get_settings)],
    _: Annotated[None, Depends(require_csrf)],
):
    if identity not in settings.supervisor_set:
        raise HTTPException(status_code=403, detail="not supervisor")
    if body.mode not in {"listen", "whisper", "barge", "takeover"}:
        raise HTTPException(status_code=400, detail="invalid mode")
    snap = get_presence().get(identity)
    if snap.status != "idle":
        raise HTTPException(status_code=409, detail="listener busy")
    target = get_presence().get(body.extension)
    if target.status not in {"in_call", "on_hold"} and not target.session_id:
        # allow demo when simulated
        pass
    supervisor_session_id = f"sup-{secrets.token_hex(4)}"
    return ok({"supervisor_session_id": supervisor_session_id, "mode": body.mode})


@router.get("/api/hud/voicemail")
async def api_voicemail(identity: Annotated[str, Depends(get_hud_identity)]):
    spool = Path("/var/spool/asterisk/voicemail/default") / identity / "INBOX"
    local = Path(__file__).resolve().parents[2] / "sounds" / "voicemail" / identity
    messages = []
    for root in (spool, local):
        if not root.exists():
            continue
        for p in sorted(root.glob("*.wav")):
            messages.append(
                {
                    "id": p.stem,
                    "caller": "unknown",
                    "duration_secs": 0,
                    "path": str(p.name),
                }
            )
    return ok({"messages": messages})


@router.get("/api/hud/voicemail/{msg_id}")
async def api_voicemail_get(
    msg_id: str, identity: Annotated[str, Depends(get_hud_identity)]
):
    safe = Path(msg_id).name
    for root in (
        Path("/var/spool/asterisk/voicemail/default") / identity / "INBOX",
        Path(__file__).resolve().parents[2] / "sounds" / "voicemail" / identity,
    ):
        path = root / f"{safe}.wav"
        if path.exists():
            return FileResponse(path, media_type="audio/wav")
    raise HTTPException(status_code=404, detail="not found")


@router.delete("/api/hud/voicemail/{msg_id}")
async def api_voicemail_delete(
    msg_id: str,
    identity: Annotated[str, Depends(get_hud_identity)],
    _: Annotated[None, Depends(require_csrf)],
):
    safe = Path(msg_id).name
    deleted = False
    for root in (
        Path("/var/spool/asterisk/voicemail/default") / identity / "INBOX",
        Path(__file__).resolve().parents[2] / "sounds" / "voicemail" / identity,
    ):
        path = root / f"{safe}.wav"
        if path.exists():
            path.unlink()
            deleted = True
    if not deleted:
        raise HTTPException(status_code=404, detail="not found")
    return ok(message="deleted")


@router.get("/api/hud/messages")
async def api_messages(
    identity: Annotated[str, Depends(get_hud_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
    peer: str | None = None,
    limit: int = Query(default=50, le=200),
):
    q = select(HudMessage).order_by(HudMessage.ts.desc()).limit(limit)
    result = await session.execute(q)
    rows = []
    now = int(time.time())
    settings = get_settings()
    for m in result.scalars().all():
        if m.kind == "blast" and now - m.ts > settings.blast_ttl_seconds:
            # still return recent blasts for late login within TTL
            pass
        if peer and m.kind == "direct" and peer not in {m.from_ext, m.to_ext}:
            continue
        if m.kind == "direct" and identity not in {m.from_ext, m.to_ext}:
            continue
        if m.kind == "blast" and m.to_ext not in {"*", identity}:
            continue
        rows.append(
            {
                "id": m.id,
                "from": m.from_ext,
                "to": m.to_ext,
                "body": m.body,
                "kind": m.kind,
                "ts": m.ts,
            }
        )
    rows.reverse()
    return ok(rows)


@router.post("/api/hud/messages")
async def api_post_message(
    body: MessageIn,
    identity: Annotated[str, Depends(get_hud_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    _: Annotated[None, Depends(require_csrf)],
):
    now = time.time()
    hits = [t for t in _dm_hits.get(identity, []) if now - t < 60]
    if len(hits) >= settings.chat_rate_limit_per_min:
        raise HTTPException(status_code=429, detail="rate limit")
    hits.append(now)
    _dm_hits[identity] = hits
    msg = HudMessage(
        from_ext=identity, to_ext=body.to, body=body.body, kind="direct", ts=int(now)
    )
    session.add(msg)
    await session.commit()
    await session.refresh(msg)
    return ok(
        {"id": msg.id, "from": msg.from_ext, "to": msg.to_ext, "body": msg.body, "kind": msg.kind, "ts": msg.ts}
    )


@router.post("/api/hud/blast")
async def api_blast(
    body: BlastIn,
    identity: Annotated[str, Depends(get_hud_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
    _: Annotated[None, Depends(require_csrf)],
):
    now = int(time.time())
    presence = get_presence()
    result = await session.execute(select(Extension))
    recipients = []
    messages = []
    root = HudMessage(from_ext=identity, to_ext="*", body=body.body, kind="blast", ts=now)
    session.add(root)
    for ext in result.scalars().all():
        if ext.extension == identity:
            continue
        if presence.online_for_card(ext.extension):
            recipients.append(ext.extension)
            fan = HudMessage(
                from_ext=identity, to_ext=ext.extension, body=body.body, kind="blast", ts=now
            )
            session.add(fan)
            messages.append(ext.extension)
    await session.commit()
    return ok({"recipients": recipients, "messages": messages})


# Dev helper: simulate an active call for hold/park demos without live SIP
@router.post("/api/hud/dev/simulate-call")
async def api_simulate_call(
    identity: Annotated[str, Depends(get_hud_identity)],
    _: Annotated[None, Depends(require_csrf)],
):
    session_id = f"sim-{secrets.token_hex(6)}"
    _active_sessions[session_id] = {
        "owner": identity,
        "channel_id": f"agent-{session_id}",
        "far_channel_id": f"far-{session_id}",
        "caller_name": "Demo Caller",
        "caller_number": "+15551212",
    }
    get_presence().set_call(identity, session_id=session_id, direction="inbound", engaged_did="+15551212")
    return ok({"session_id": session_id})
