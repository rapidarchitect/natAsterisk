from __future__ import annotations

import csv
import io
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import ExtensionAdminIn
from app.db.session import get_session
from app.models.entities import Extension, QueueSpec, SipTrunk, UnavailableInterval
from app.services.config_gen import generate_pjsip_extensions, generate_queues_conf
from app.settings import Settings, get_settings

router = APIRouter(prefix="/api/admin", tags=["admin-min"])


def ok(data: Any = None, message: str | None = None) -> dict:
    body: dict[str, Any] = {"status": "ok"}
    if data is not None:
        body["data"] = data
    if message is not None:
        body["message"] = message
    return body


@router.get("/extensions")
async def list_extensions(session: Annotated[AsyncSession, Depends(get_session)]):
    result = await session.execute(select(Extension))
    return ok(
        [
            {
                "extension": e.extension,
                "display_name": e.display_name,
                "hide_from_dashboard": e.hide_from_dashboard,
                "login_disabled": e.login_disabled,
            }
            for e in result.scalars().all()
        ]
    )


@router.post("/extensions")
async def upsert_extension(
    body: ExtensionAdminIn, session: Annotated[AsyncSession, Depends(get_session)]
):
    result = await session.execute(select(Extension).where(Extension.extension == body.extension))
    ext = result.scalar_one_or_none()
    if ext is None:
        ext = Extension(extension=body.extension, sip_password=body.sip_password)
        session.add(ext)
    ext.display_name = body.display_name
    ext.sip_password = body.sip_password
    ext.hide_from_dashboard = body.hide_from_dashboard
    ext.login_disabled = body.login_disabled
    await session.commit()
    return ok({"extension": ext.extension})


@router.post("/reload/pjsip")
async def reload_pjsip(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    out = Path("/tmp/natasterisk-generated-pjsip.conf")
    await generate_pjsip_extensions(session, out)
    return ok({"path": str(out)}, message="generated; mount/reload into Asterisk in ops")


@router.post("/reload/queues")
async def reload_queues(session: Annotated[AsyncSession, Depends(get_session)]):
    out = Path("/tmp/natasterisk-generated-queues.conf")
    await generate_queues_conf(session, out)
    return ok({"path": str(out)}, message="generated")


@router.get("/trunks")
async def list_trunks(session: Annotated[AsyncSession, Depends(get_session)]):
    result = await session.execute(select(SipTrunk))
    return ok(
        [{"name": t.name, "dest": t.dest, "enabled": t.enabled} for t in result.scalars().all()]
    )


@router.get("/queues")
async def list_queues(session: Annotated[AsyncSession, Depends(get_session)]):
    result = await session.execute(select(QueueSpec))
    return ok(
        [
            {"name": q.name, "mode": q.mode, "members": q.members}
            for q in result.scalars().all()
        ]
    )


@router.get("/break-report.csv")
async def break_report(session: Annotated[AsyncSession, Depends(get_session)]):
    result = await session.execute(select(UnavailableInterval).order_by(UnavailableInterval.started_at))
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["identity", "started_at", "ended_at", "duration_secs"])
    for row in result.scalars().all():
        ended = row.ended_at or datetime.utcnow()
        dur = int((ended - row.started_at).total_seconds()) if row.started_at else 0
        writer.writerow(
            [
                row.identity,
                row.started_at.isoformat() if row.started_at else "",
                row.ended_at.isoformat() if row.ended_at else "",
                dur,
            ]
        )
    return PlainTextResponse(buf.getvalue(), media_type="text/csv")


@router.get("/ringtones")
async def admin_ringtones():
    sounds = Path(__file__).resolve().parents[2] / "sounds" / "ringtones"
    files = [{"id": p.stem, "label": p.stem} for p in sorted(sounds.glob("*.wav"))] if sounds.exists() else []
    return ok({"files": files})
