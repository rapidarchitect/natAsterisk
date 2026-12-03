from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Extension(Base):
    __tablename__ = "extensions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    extension: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(128), default="")
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sip_password: Mapped[str] = mapped_column(String(128))
    login_disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    voicemail_disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    hide_from_dashboard: Mapped[bool] = mapped_column(Boolean, default=False)
    call_forwarding_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    call_forwarding_destination: Mapped[str | None] = mapped_column(String(128), nullable=True)
    call_forwarding_timeout: Mapped[int] = mapped_column(Integer, default=30)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PresenceState(Base):
    __tablename__ = "presence_states"

    identity: Mapped[str] = mapped_column(String(32), primary_key=True)
    status: Mapped[str] = mapped_column(String(32), default="offline")
    note: Mapped[str | None] = mapped_column(String(32), nullable=True)
    break_since: Mapped[int | None] = mapped_column(Integer, nullable=True)
    idle_since: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_call_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_updated: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UnavailableInterval(Base):
    __tablename__ = "unavailable_intervals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    identity: Mapped[str] = mapped_column(String(32), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class HudMessage(Base):
    __tablename__ = "hud_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    from_ext: Mapped[str] = mapped_column(String(32), index=True)
    to_ext: Mapped[str] = mapped_column(String(32), index=True)  # "*" for blast
    body: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16), default="direct")  # direct|blast
    ts: Mapped[int] = mapped_column(Integer, index=True)


class CallRecord(Base):
    __tablename__ = "call_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    call_id: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    direction: Mapped[str] = mapped_column(String(16), default="internal")
    status: Mapped[str] = mapped_column(String(32), default="answered")
    from_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    to_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    caller_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    agent: Mapped[str | None] = mapped_column(String(32), nullable=True)
    queue: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recording_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SipTrunk(Base):
    __tablename__ = "sip_trunks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    dest: Mapped[str] = mapped_column(String(255))
    transport: Mapped[str] = mapped_column(String(16), default="udp")
    username: Mapped[str | None] = mapped_column(String(128), nullable=True)
    password: Mapped[str | None] = mapped_column(String(128), nullable=True)
    inbound_hosts: Mapped[str | None] = mapped_column(Text, nullable=True)
    direction: Mapped[str] = mapped_column(String(32), default="bidirectional")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class RoutingRule(Base):
    __tablename__ = "routing_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    priority: Mapped[int] = mapped_column(Integer, default=100)
    match_pattern: Mapped[str] = mapped_column(String(128), default=".*")
    action: Mapped[str] = mapped_column(String(32), default="local")  # local|forward|queue|app|reject
    dest: Mapped[str | None] = mapped_column(String(255), nullable=True)
    calendar_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)


class QueueSpec(Base):
    __tablename__ = "queues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    mode: Mapped[str] = mapped_column(String(32), default="parallel")  # sequential|parallel|longest_idle
    members: Mapped[str] = mapped_column(Text, default="801,802")  # comma-separated
    wait_timeout_secs: Mapped[int] = mapped_column(Integer, default=20)
    accept_immediately: Mapped[bool] = mapped_column(Boolean, default=False)
