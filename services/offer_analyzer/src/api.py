"""FastAPI gateway for asynchronous affiliate offer ingestion and query API."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from services.common.config import get_settings
from services.offer_analyzer.src.database import OfferAnalysis, get_async_session, init_db_async
from services.offer_analyzer.src.schemas import (
    HealthResponse,
    OfferAcceptedResponse,
    OfferAnalysisResponse,
    OfferListResponse,
    OfferRequest,
)
from services.offer_analyzer.src.tasks import process_affiliate_offer

TaskDispatcher = Callable[[dict[str, Any]], str]


def _celery_dispatcher(payload: dict[str, Any]) -> str:
    task = process_affiliate_offer.delay(payload)
    return str(task.id)


def get_task_dispatcher() -> TaskDispatcher:
    """Dependency returning the callable that enqueues offer analysis jobs."""
    return _celery_dispatcher


def _to_response(row: OfferAnalysis) -> OfferAnalysisResponse:
    return OfferAnalysisResponse(
        id=row.id,
        offer_id=row.offer_id,
        title=row.title,
        description=row.description,
        category=row.category,
        risk_score=row.risk_score,
        is_high_risk=row.is_high_risk,
        geos=row.geos,
        red_flags=json.loads(row.red_flags_json or "[]"),
        reasoning=row.reasoning,
        provider=row.provider,
        latency_ms=row.latency_ms,
        status=row.status,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize database schema on startup."""
    await init_db_async()
    yield


app = FastAPI(
    title="DeltaFunc Offer Analyzer API",
    description="Async HTTP 202 ingestion gateway and compliance query API for affiliate offers.",
    version="1.0.0",
    lifespan=lifespan,
)


@app.post(
    "/api/v1/offers/process",
    response_model=OfferAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def process_offer(
    offer: OfferRequest,
    dispatch: TaskDispatcher = Depends(get_task_dispatcher),  # noqa: B008
) -> OfferAcceptedResponse:
    """Accept an affiliate offer and enqueue it for asynchronous LLM risk scoring."""
    task_id = dispatch(offer.model_dump())
    return OfferAcceptedResponse(
        message="Offer queued for AI risk analysis",
        offer_id=offer.offer_id,
        task_id=task_id,
        status="Accepted",
    )


@app.get("/api/v1/offers", response_model=OfferListResponse)
async def list_offers(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    min_risk: float | None = Query(default=None, ge=0.0, le=100.0),
    category: str | None = Query(default=None),
    session: AsyncSession = Depends(get_async_session),  # noqa: B008
) -> OfferListResponse:
    """List analyzed affiliate offers with optional risk and category filters."""
    filters = []
    if min_risk is not None:
        filters.append(OfferAnalysis.risk_score >= min_risk)
    if category is not None:
        filters.append(OfferAnalysis.category == category)

    count_stmt = select(func.count(OfferAnalysis.id)).where(*filters)
    total = int((await session.scalar(count_stmt)) or 0)

    items_stmt = (
        select(OfferAnalysis)
        .where(*filters)
        .order_by(OfferAnalysis.risk_score.desc(), OfferAnalysis.id.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = (await session.scalars(items_stmt)).all()
    return OfferListResponse(
        items=[_to_response(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@app.get("/api/v1/offers/{offer_id}", response_model=OfferAnalysisResponse)
async def get_offer(
    offer_id: str,
    session: AsyncSession = Depends(get_async_session),  # noqa: B008
) -> OfferAnalysisResponse:
    """Fetch a single analyzed affiliate offer by business offer_id."""
    row = await session.scalar(select(OfferAnalysis).where(OfferAnalysis.offer_id == offer_id))
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Offer '{offer_id}' not found",
        )
    return _to_response(row)


@app.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Return service readiness and active LLM provider."""
    return HealthResponse(
        status="ok",
        service="offer_analyzer",
        llm_provider=get_settings().llm_provider,
    )
