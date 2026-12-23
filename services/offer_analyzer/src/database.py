"""SQLAlchemy 2.0 ORM models and lazily initialized sync/async engines."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from functools import lru_cache

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, create_engine
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from services.common.config import get_settings


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """Base declarative class for Offer Analyzer ORM models."""


class OfferAnalysis(Base):
    """Persisted AI classification and fraud risk score for an affiliate offer."""

    __tablename__ = "offer_analysis"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    offer_id: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    category: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    risk_score: Mapped[float] = mapped_column(Float, index=True, nullable=False)
    is_high_risk: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    geos: Mapped[str] = mapped_column(Text, default="WW", nullable=False)
    red_flags_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    reasoning: Mapped[str] = mapped_column(Text, default="", nullable=False)
    provider: Mapped[str] = mapped_column(String(32), default="mock", nullable=False)
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="completed", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now, nullable=False
    )


@lru_cache(maxsize=1)
def get_sync_engine():
    """Return lazily created sync SQLAlchemy engine for Celery workers."""
    url = get_settings().sync_database_url
    return create_engine(url, pool_pre_ping=True, future=True)


@lru_cache(maxsize=1)
def get_sync_session_factory() -> sessionmaker[Session]:
    """Return lazily created sync session factory."""
    return sessionmaker(bind=get_sync_engine(), autocommit=False, autoflush=False, future=True)


@lru_cache(maxsize=1)
def get_async_engine() -> AsyncEngine:
    """Return lazily created async SQLAlchemy engine for FastAPI."""
    url = get_settings().async_database_url
    return create_async_engine(url, pool_pre_ping=True)


@lru_cache(maxsize=1)
def get_async_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return lazily created async session factory."""
    return async_sessionmaker(bind=get_async_engine(), expire_on_commit=False)


def init_db_sync() -> None:
    """Create database tables using the synchronous engine."""
    Base.metadata.create_all(bind=get_sync_engine())


async def init_db_async() -> None:
    """Create database tables using the asynchronous engine."""
    engine = get_async_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def get_async_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding an async database session."""
    session_factory = get_async_session_factory()
    async with session_factory() as session:
        yield session
