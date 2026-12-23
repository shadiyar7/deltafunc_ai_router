"""FastAPI service for safe read-only Text-to-SQL analytics and Qdrant competitor RAG."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from functools import lru_cache
from typing import Any

import asyncpg
from fastapi import Depends, FastAPI, HTTPException, status
from pydantic import BaseModel, Field

from services.common.config import get_settings
from services.common.llm import LLMClient, get_llm_client
from services.manager_assistant.qdrant_rag import (
    CompetitorOffer,
    CompetitorOfferRAG,
    CompetitorSearchHit,
)
from services.manager_assistant.sql_guard import SQLValidationError, validate_readonly_sql

SCHEMA_DESCRIPTION = (
    "Table: offer_analysis\n"
    "Columns: id (int), offer_id (varchar), title (varchar), description (text), "
    "category (varchar), risk_score (float 0-100), is_high_risk (bool), "
    "geos (text), reasoning (text), provider (varchar), status (varchar), created_at (timestamptz)"
)

SQLExecutor = Callable[[str], Awaitable[list[dict[str, Any]]]]


class ChatRequest(BaseModel):
    """Natural-language analytics question from an affiliate manager."""

    query: str = Field(min_length=2, max_length=500)


class ChatResponse(BaseModel):
    """Validated SQL, database rows, and natural-language answer."""

    question: str
    sql_executed: str
    row_count: int
    raw_data: list[dict[str, Any]]
    answer: str
    latency_ms: float


class IndexOffersRequest(BaseModel):
    """Batch of competitor offers to embed and upsert into Qdrant."""

    offers: list[CompetitorOffer] = Field(min_length=1, max_length=500)


class IndexOffersResponse(BaseModel):
    """Result of indexing competitor offers."""

    indexed_count: int


class SearchOffersRequest(BaseModel):
    """Semantic search query against the competitor offer vector collection."""

    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=5, ge=1, le=50)


class SearchOffersResponse(BaseModel):
    """Ranked semantic search hits."""

    query: str
    hits: list[CompetitorSearchHit]


class AssistantHealthResponse(BaseModel):
    """Service readiness metadata."""

    status: str
    service: str
    llm_provider: str
    embedding_provider: str


async def _default_sql_executor(sql_query: str) -> list[dict[str, Any]]:
    """Execute a validated SQL query inside a PostgreSQL read-only transaction."""
    dsn = get_settings().asyncpg_dsn
    conn = await asyncpg.connect(dsn, timeout=5.0)
    try:
        async with conn.transaction(readonly=True):
            rows = await conn.fetch(sql_query)
            return [dict(row) for row in rows]
    finally:
        await conn.close()


def get_sql_executor() -> SQLExecutor:
    """Dependency returning the SQL execution coroutine."""
    return _default_sql_executor


def get_assistant_llm() -> LLMClient:
    """Dependency returning the configured LLM client."""
    return get_llm_client(get_settings())


@lru_cache(maxsize=1)
def get_rag_service() -> CompetitorOfferRAG:
    """Dependency returning the lazily initialized Qdrant RAG service."""
    return CompetitorOfferRAG()


app = FastAPI(
    title="DeltaFunc Manager Assistant API",
    description="Safe read-only Text-to-SQL analytics and Qdrant semantic competitor search.",
    version="1.0.0",
)


@app.post("/api/v1/chat", response_model=ChatResponse)
async def chat_with_assistant(
    request: ChatRequest,
    llm: LLMClient = Depends(get_assistant_llm),  # noqa: B008
    execute_sql: SQLExecutor = Depends(get_sql_executor),  # noqa: B008
) -> ChatResponse:
    """Translate a question into validated read-only SQL, execute it, and summarize results."""
    started = time.perf_counter()
    raw_sql = llm.generate_sql(request.query, SCHEMA_DESCRIPTION)
    try:
        safe_sql = validate_readonly_sql(raw_sql)
    except SQLValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Rejected unsafe SQL query: {exc}",
        ) from exc

    try:
        rows = await execute_sql(safe_sql)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database query failed: {exc}",
        ) from exc

    answer = llm.summarize_sql_result(request.query, safe_sql, rows)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 3)

    return ChatResponse(
        question=request.query,
        sql_executed=safe_sql,
        row_count=len(rows),
        raw_data=rows,
        answer=answer,
        latency_ms=elapsed_ms,
    )


@app.post("/api/chat", response_model=ChatResponse, include_in_schema=False)
async def chat_legacy(
    request: ChatRequest,
    llm: LLMClient = Depends(get_assistant_llm),  # noqa: B008
    execute_sql: SQLExecutor = Depends(get_sql_executor),  # noqa: B008
) -> ChatResponse:
    """Legacy alias for /api/v1/chat."""
    return await chat_with_assistant(request, llm=llm, execute_sql=execute_sql)


@app.post("/api/v1/rag/offers", response_model=IndexOffersResponse)
async def index_competitor_offers(
    request: IndexOffersRequest,
    rag: CompetitorOfferRAG = Depends(get_rag_service),  # noqa: B008
) -> IndexOffersResponse:
    """Embed and upsert competitor offers into Qdrant."""
    try:
        indexed = rag.upsert_offers(request.offers)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Qdrant indexing failed: {exc}",
        ) from exc
    return IndexOffersResponse(indexed_count=indexed)


@app.post("/api/v1/rag/search", response_model=SearchOffersResponse)
async def search_competitor_offers(
    request: SearchOffersRequest,
    rag: CompetitorOfferRAG = Depends(get_rag_service),  # noqa: B008
) -> SearchOffersResponse:
    """Search indexed competitor offers semantically via Qdrant."""
    try:
        hits = rag.search(request.query, limit=request.limit)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Qdrant search failed: {exc}",
        ) from exc
    return SearchOffersResponse(query=request.query, hits=hits)


@app.get("/health", response_model=AssistantHealthResponse)
async def health_check() -> AssistantHealthResponse:
    """Return service health and active providers."""
    cfg = get_settings()
    return AssistantHealthResponse(
        status="ok",
        service="manager_assistant",
        llm_provider=cfg.llm_provider,
        embedding_provider=cfg.embedding_provider,
    )
