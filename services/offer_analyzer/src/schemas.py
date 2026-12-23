"""Pydantic request and response schemas for Offer Analyzer API."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class OfferRequest(BaseModel):
    """Incoming affiliate offer payload submitted for asynchronous classification."""

    offer_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=500)
    description: str = Field(default="", max_length=4000)


class OfferAcceptedResponse(BaseModel):
    """Immediate HTTP 202 response confirming broker dispatch."""

    message: str
    offer_id: str
    task_id: str
    status: str = "Accepted"


class OfferAnalysisResponse(BaseModel):
    """Persisted classification result returned from PostgreSQL."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    offer_id: str
    title: str
    description: str
    category: str
    risk_score: float
    is_high_risk: bool
    geos: str
    red_flags: list[str]
    reasoning: str
    provider: str
    latency_ms: float
    status: str
    created_at: datetime
    updated_at: datetime


class OfferListResponse(BaseModel):
    """Paginated list of analyzed affiliate offers."""

    items: list[OfferAnalysisResponse]
    total: int
    limit: int
    offset: int


class HealthResponse(BaseModel):
    """Service health report."""

    status: str
    service: str
    llm_provider: str
