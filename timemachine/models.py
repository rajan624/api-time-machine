from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from timemachine.db import Base


def now():
    return datetime.now(timezone.utc)


class Recording(Base):
    """One real request/response pair captured from the running (old) API."""
    __tablename__ = "recordings"
    id: Mapped[int] = mapped_column(primary_key=True)
    session: Mapped[str] = mapped_column(String(100), index=True)  # e.g. "prod-2026-12-08"
    method: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(String(2000))  # includes query string
    req_headers: Mapped[dict] = mapped_column(JSON, default=dict)
    req_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[int] = mapped_column(Integer)
    resp_headers: Mapped[dict] = mapped_column(JSON, default=dict)
    resp_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[float] = mapped_column(Float, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Replay(Base):
    """One run of a session's recordings against a new target version."""
    __tablename__ = "replays"
    id: Mapped[int] = mapped_column(primary_key=True)
    session: Mapped[str] = mapped_column(String(100), index=True)
    target_url: Mapped[str] = mapped_column(String(500))
    ignore_paths: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|running|done|failed
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    total: Mapped[int] = mapped_column(Integer, default=0)
    breaking: Mapped[int] = mapped_column(Integer, default=0)
    suspicious: Mapped[int] = mapped_column(Integer, default=0)
    safe: Mapped[int] = mapped_column(Integer, default=0)
    duration_s: Mapped[float] = mapped_column(Float, default=0)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)  # AI or rule-based
    summary_mode: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ReplayResult(Base):
    __tablename__ = "replay_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    replay_id: Mapped[int] = mapped_column(ForeignKey("replays.id"), index=True)
    recording_id: Mapped[int] = mapped_column(ForeignKey("recordings.id"))
    new_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    verdict: Mapped[str] = mapped_column(String(20))  # same|safe|suspicious|breaking
    changes: Mapped[list] = mapped_column(JSON, default=list)
