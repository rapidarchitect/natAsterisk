from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import ClickToCallIn
from app.db.session import get_session
from app.security import require_api_scope
from app.services.asterisk_ari import get_ari
from app.services.cdr import list_cdr, record_call, serialize_cdr
from app.settings import Settings, get_settings

router = APIRouter(prefix="/api/v1", tags=["external-api"])


def ok(data: Any = None, message: str | None = None) -> dict:
    body: dict[str, Any] = {"status": "ok"}
    if data is not None:
        body["data"] = data
    if message is not None:
        body["message"] = message
    return body


@router.get("/cdr")
async def get_cdr(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    start: datetime = Query(...),
    end: datetime = Query(...),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    await require_api_scope(request, settings, "cdr:read")
    if end < start:
        raise HTTPException(status_code=400, detail="invalid time range")
    rows = await list_cdr(session, start=start, end=end, limit=limit, offset=offset)
    return ok({"items": [serialize_cdr(r) for r in rows], "limit": limit, "offset": offset})


@router.get("/transcripts")
async def get_transcripts(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    start: datetime = Query(...),
    end: datetime = Query(...),
):
    await require_api_scope(request, settings, "transcript:read")
    if end < start:
        raise HTTPException(status_code=400, detail="invalid time range")
    # SenseVoice out of scope for v1
    return JSON501()


def JSON501() -> Any:
    from fastapi.responses import JSONResponse

    return JSONResponse(
        {"status": "error", "message": "transcripts not implemented in v1"},
        status_code=501,
    )


@router.post("/click-to-call", status_code=202)
async def click_to_call(
    body: ClickToCallIn,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    await require_api_scope(request, settings, "call:originate")
    call_id = str(uuid4())
    agent_leg = None
    dest_leg = None
    try:
        ari = get_ari()
        originated = await ari.originate(
            f"PJSIP/{body.extension}",
            app="national-rwi",
            caller_id=f"ClickToCall <{body.destination}>",
            variables={"DESTINATION": body.destination, "CALL_ID": call_id},
        )
        agent_leg = originated.get("id")
    except Exception:
        agent_leg = f"pending-{body.extension}"
        dest_leg = f"pending-{body.destination}"

    await record_call(
        session,
        call_id=call_id,
        direction="outbound",
        status="originating",
        from_number=body.extension,
        to_number=body.destination,
        started_at=datetime.now(timezone.utc),
        agent=body.extension,
    )
    return ok(
        {
            "call_id": call_id,
            "agent_leg": agent_leg,
            "destination_leg": dest_leg,
            "extension": body.extension,
            "destination": body.destination,
        }
    )
