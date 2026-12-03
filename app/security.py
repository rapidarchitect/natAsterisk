from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.models.entities import Extension
from app.settings import Settings, get_settings


def _sign(secret: str, payload: str) -> str:
    return hmac.new(
        f"hud-session:{secret}".encode(), payload.encode(), hashlib.sha256
    ).hexdigest()


def make_hud_session_token(extension: str, settings: Settings | None = None) -> str:
    settings = settings or get_settings()
    expires = int(time.time()) + settings.hud_session_ttl_hours * 3600
    payload = f"{extension}:{expires}"
    sig = _sign(settings.session_secret, payload)
    return f"{payload}:{sig}"


def parse_hud_session_token(token: str, settings: Settings | None = None) -> str:
    settings = settings or get_settings()
    try:
        extension, expires_s, sig = token.split(":", 2)
        expires = int(expires_s)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="invalid session") from exc
    payload = f"{extension}:{expires}"
    expected = _sign(settings.session_secret, payload)
    if not hmac.compare_digest(expected, sig):
        raise HTTPException(status_code=401, detail="invalid session")
    if expires < int(time.time()):
        raise HTTPException(status_code=401, detail="session expired")
    return extension


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


async def load_extension(session: AsyncSession, extension: str) -> Extension:
    result = await session.execute(select(Extension).where(Extension.extension == extension))
    ext = result.scalar_one_or_none()
    if not ext:
        raise HTTPException(status_code=401, detail="unknown extension")
    return ext


async def get_hud_identity(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
    nationalpbx_hud_session: Annotated[str | None, Cookie()] = None,
) -> str:
    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
    elif nationalpbx_hud_session:
        token = nationalpbx_hud_session
    if not token:
        accept = request.headers.get("accept", "")
        if "application/json" in accept or request.url.path.startswith("/api/"):
            raise HTTPException(status_code=401, detail="unauthorized")
        raise HTTPException(
            status_code=status.HTTP_307_TEMPORARY_REDIRECT,
            headers={"Location": f"/hud/login?next={request.url.path}"},
        )
    extension = parse_hud_session_token(token, settings)
    ext = await load_extension(session, extension)
    if ext.login_disabled:
        raise HTTPException(status_code=403, detail="login disabled")
    return extension


async def require_csrf(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
    csrf_token: Annotated[str | None, Cookie(alias="csrf_token")] = None,
    x_csrf_token: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    if authorization and authorization.lower().startswith("bearer "):
        return
    if not csrf_token or not x_csrf_token or not hmac.compare_digest(csrf_token, x_csrf_token):
        raise HTTPException(status_code=403, detail="csrf failed")


def parse_api_tokens(settings: Settings) -> dict[str, set[str]]:
    """token -> scopes. Format: token:scope,scope;token2:scope"""
    out: dict[str, set[str]] = {}
    for part in settings.api_tokens.split(";"):
        part = part.strip()
        if not part or ":" not in part:
            continue
        token, scopes = part.split(":", 1)
        out[token.strip()] = {s.strip() for s in scopes.split(",") if s.strip()}
    return out


def parse_rwi_tokens(settings: Settings) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for part in settings.rwi_tokens.split(";"):
        part = part.strip()
        if not part or ":" not in part:
            continue
        token, scopes = part.split(":", 1)
        out[token.strip()] = {s.strip() for s in scopes.split(",") if s.strip()}
    return out


async def require_api_scope(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    required: str,
) -> str:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    token = auth.split(" ", 1)[1].strip()
    scopes = parse_api_tokens(settings).get(token)
    if not scopes or required not in scopes:
        raise HTTPException(status_code=403, detail="insufficient scope")
    return token
