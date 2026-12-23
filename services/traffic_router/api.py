"""FastAPI service for predictive affiliate traffic routing (TDS) and fraud detection."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, Field

from services.common.config import get_settings
from services.traffic_router.anomaly_detector import (
    AffiliateTrafficRecord,
    AnomalyDetectionResponse,
    TrafficAnomalyDetector,
)
from services.traffic_router.train_model import (
    ModelArtifacts,
    load_model_artifacts,
    train_and_save_model,
)


class ClickRequest(BaseModel):
    """Incoming click context used to select the highest-converting offer."""

    user_geo: str = Field(min_length=2, max_length=10)
    device: str = Field(min_length=2, max_length=32)
    time_of_day: str = Field(min_length=2, max_length=32)


class OfferScore(BaseModel):
    """Predicted conversion probability for a candidate offer."""

    offer_id: str
    predicted_conversion_rate: float


class RouteResponse(BaseModel):
    """Selected offer redirect recommendation with latency metadata."""

    action: str = "redirect"
    offer_id: str
    predicted_conversion_rate: float
    redirect_url: str
    unseen_features: list[str] = Field(default_factory=list)
    runner_ups: list[OfferScore] = Field(default_factory=list)
    routing_latency_ms: float


class AnomalyBatchRequest(BaseModel):
    """Batch of affiliate traffic stats for Isolation Forest fraud scoring."""

    records: list[AffiliateTrafficRecord] = Field(min_length=1, max_length=5000)
    contamination: float = Field(default=0.2, gt=0.0, lt=0.5)


class RouterHealthResponse(BaseModel):
    """Health and model readiness status."""

    status: str
    service: str
    model_loaded: bool
    offers_count: int


_STATE: dict[str, ModelArtifacts | None] = {"artifacts": None}


def ensure_artifacts_loaded(model_dir: Path | str | None = None) -> ModelArtifacts:
    """Load persisted ML artifacts, training defaults automatically if missing."""
    target_dir = Path(model_dir) if model_dir is not None else get_settings().model_dir
    if not (target_dir / "tds_model.pkl").exists():
        train_and_save_model(target_dir)
    artifacts = load_model_artifacts(target_dir)
    _STATE["artifacts"] = artifacts
    return artifacts


def _encode_safe(encoder, value: str, label_name: str, unseen: list[str]) -> int:
    if value in encoder.classes_:
        return int(encoder.transform([value])[0])
    unseen.append(f"{label_name}={value}")
    return 0


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Load or auto-train ML model artifacts on service startup."""
    ensure_artifacts_loaded()
    yield


app = FastAPI(
    title="DeltaFunc Smart Traffic Router (TDS)",
    description="Predictive RandomForest offer routing and Isolation Forest anomaly detection.",
    version="2.0.0",
    lifespan=lifespan,
)


def _route_click(click: ClickRequest) -> RouteResponse:
    started = time.perf_counter()
    artifacts = _STATE["artifacts"] or ensure_artifacts_loaded()

    unseen: list[str] = []
    geo_enc = _encode_safe(artifacts.le_geo, click.user_geo, "user_geo", unseen)
    dev_enc = _encode_safe(artifacts.le_device, click.device, "device", unseen)
    time_enc = _encode_safe(artifacts.le_time, click.time_of_day, "time_of_day", unseen)

    offers = list(artifacts.le_offer.classes_)
    offer_encs = artifacts.le_offer.transform(offers)
    batch = pd.DataFrame(
        {
            "user_geo_enc": [geo_enc] * len(offers),
            "device_enc": [dev_enc] * len(offers),
            "time_enc": [time_enc] * len(offers),
            "offer_enc": offer_encs,
        }
    )
    probs = artifacts.model.predict_proba(batch)[:, 1]
    scored = sorted(
        (
            OfferScore(offer_id=str(offer), predicted_conversion_rate=round(float(prob), 4))
            for offer, prob in zip(offers, probs, strict=True)
        ),
        key=lambda item: item.predicted_conversion_rate,
        reverse=True,
    )
    best = scored[0]
    elapsed_ms = round((time.perf_counter() - started) * 1000, 3)

    return RouteResponse(
        offer_id=best.offer_id,
        predicted_conversion_rate=best.predicted_conversion_rate,
        redirect_url=f"https://deltafunc.example.com/track?offer={best.offer_id}",
        unseen_features=unseen,
        runner_ups=scored[1:3],
        routing_latency_ms=elapsed_ms,
    )


@app.post("/api/v1/route", response_model=RouteResponse)
async def route_traffic_v1(click: ClickRequest) -> RouteResponse:
    """Predict conversion probabilities across offers and return the best route."""
    try:
        return _route_click(click)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc


@app.post("/api/route", response_model=RouteResponse, include_in_schema=False)
async def route_traffic_legacy(click: ClickRequest) -> RouteResponse:
    """Legacy alias for /api/v1/route."""
    return await route_traffic_v1(click)


@app.post("/api/v1/anomalies/detect", response_model=AnomalyDetectionResponse)
async def detect_anomalies(request: AnomalyBatchRequest) -> AnomalyDetectionResponse:
    """Run Isolation Forest fraud anomaly detection on a batch of affiliate metrics."""
    detector = TrafficAnomalyDetector(contamination=request.contamination)
    return detector.detect(request.records)


@app.get("/health", response_model=RouterHealthResponse)
async def health_check() -> RouterHealthResponse:
    """Return service health and model readiness."""
    artifacts = _STATE["artifacts"]
    offers_count = len(artifacts.le_offer.classes_) if artifacts is not None else 0
    return RouterHealthResponse(
        status="ok",
        service="traffic_router",
        model_loaded=artifacts is not None,
        offers_count=offers_count,
    )
