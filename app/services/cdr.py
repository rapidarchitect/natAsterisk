from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import CallRecord


async def list_cdr(
    session: AsyncSession,
    *,
    start: datetime,
    end: datetime,
    limit: int = 50,
    offset: int = 0,
) -> list[CallRecord]:
    result = await session.execute(
        select(CallRecord)
        .where(CallRecord.started_at >= start, CallRecord.started_at <= end)
        .order_by(CallRecord.started_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(result.scalars().all())


def serialize_cdr(row: CallRecord) -> dict:
    return {
        "call_id": row.call_id,
        "direction": row.direction,
        "status": row.status,
        "from": row.from_number,
        "to": row.to_number,
        "caller_name": row.caller_name,
        "agent": row.agent,
        "queue": row.queue,
        "recording_url": row.recording_url,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "answered_at": row.answered_at.isoformat() if row.answered_at else None,
        "ended_at": row.ended_at.isoformat() if row.ended_at else None,
    }


async def record_call(
    session: AsyncSession,
    *,
    call_id: str,
    direction: str,
    status: str,
    from_number: str | None,
    to_number: str | None,
    started_at: datetime,
    agent: str | None = None,
    queue: str | None = None,
    caller_name: str | None = None,
    recording_url: str | None = None,
    answered_at: datetime | None = None,
    ended_at: datetime | None = None,
) -> CallRecord:
    row = CallRecord(
        call_id=call_id,
        direction=direction,
        status=status,
        from_number=from_number,
        to_number=to_number,
        caller_name=caller_name,
        agent=agent,
        queue=queue,
        recording_url=recording_url,
        started_at=started_at,
        answered_at=answered_at,
        ended_at=ended_at,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row
