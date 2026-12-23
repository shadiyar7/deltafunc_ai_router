"""Shared pytest fixtures for DeltaFunc AI Router."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, sessionmaker

from services.common.llm import MockLLMClient
from services.offer_analyzer.src.database import Base


@pytest.fixture
def mock_llm() -> MockLLMClient:
    """Return a deterministic mock LLM client."""
    return MockLLMClient(risk_threshold=80.0)


@pytest.fixture
def sync_session_factory(tmp_path: Path) -> sessionmaker[Session]:
    """Create an isolated SQLite database for synchronous worker tests."""
    db_file = tmp_path / "sync_test.db"
    engine = create_engine(f"sqlite:///{db_file}", future=True)
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autocommit=False, autoflush=False, future=True)


@pytest.fixture
async def async_session_factory(
    tmp_path: Path,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Create an isolated async SQLite database for FastAPI endpoint tests."""
    db_file = tmp_path / "async_test.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()
