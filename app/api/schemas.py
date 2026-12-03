from __future__ import annotations

from pydantic import BaseModel, Field


class Envelope(BaseModel):
    status: str = "ok"
    data: dict | list | None = None
    message: str | None = None


class PresenceIn(BaseModel):
    status: str
    note: str | None = Field(default=None, max_length=8)


class SessionIn(BaseModel):
    session_id: str | None = None


class HoldAnswerIn(BaseModel):
    hold_id: str


class TakeIn(BaseModel):
    source: str  # hold|park|queue
    id: str
    target_extension: str | None = None


class TransferIn(BaseModel):
    session_id: str | None = None
    target: str


class ConferenceIn(BaseModel):
    session_id: str | None = None
    target: str | None = None


class DropMessageIn(BaseModel):
    session_id: str | None = None
    which: str  # short|long


class ListenIn(BaseModel):
    extension: str
    mode: str = "listen"  # listen|whisper|barge|takeover


class MessageIn(BaseModel):
    to: str
    body: str = Field(max_length=2000)


class BlastIn(BaseModel):
    body: str = Field(max_length=2000)


class ClickToCallIn(BaseModel):
    extension: str
    destination: str


class ExtensionAdminIn(BaseModel):
    extension: str
    display_name: str = ""
    sip_password: str
    hide_from_dashboard: bool = False
    login_disabled: bool = False
