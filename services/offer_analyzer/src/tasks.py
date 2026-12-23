"""Celery tasks and testable domain logic for affiliate offer analysis."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from services.common.config import Settings, get_settings
from services.common.llm import LLMClient, get_llm_client
from services.offer_analyzer.src.celery_app import celery
from services.offer_analyzer.src.database import (
    OfferAnalysis,
    get_sync_session_factory,
    init_db_sync,
)

logger = logging.getLogger(__name__)

WebhookSender = Callable[[str, dict[str, Any]], None]


def _default_webhook_sender(url: str, payload: dict[str, Any]) -> None:
    response = httpx.post(url, json=payload, timeout=5.0)
    response.raise_for_status()


def analyze_and_persist_offer(
    payload: dict[str, Any],
    *,
    llm_client: LLMClient | None = None,
    session_factory: sessionmaker[Session] | None = None,
    settings: Settings | None = None,
    webhook_sender: WebhookSender | None = None,
) -> dict[str, Any]:
    """Classify an offer, upsert results into SQL storage, and send fraud alerts if needed."""
    cfg = settings or get_settings()
    client = llm_client or get_llm_client(cfg)
    maker = session_factory or get_sync_session_factory()
    sender = webhook_sender or _default_webhook_sender

    offer_id = str(payload["offer_id"])
    title = str(payload["title"])
    description = str(payload.get("description", ""))

    result = client.classify_offer(title=title, description=description)
    is_high_risk = result.risk_score >= cfg.fraud_risk_threshold
    geos_csv = ",".join(result.target_geos) if result.target_geos else "WW"
    red_flags_json = json.dumps(result.red_flags, ensure_ascii=False)

    with maker() as session:
        existing = session.scalar(select(OfferAnalysis).where(OfferAnalysis.offer_id == offer_id))
        if existing is None:
            record = OfferAnalysis(
                offer_id=offer_id,
                title=title,
                description=description,
                category=result.vertical,
                risk_score=result.risk_score,
                is_high_risk=is_high_risk,
                geos=geos_csv,
                red_flags_json=red_flags_json,
                reasoning=result.reasoning,
                provider=result.provider,
                latency_ms=result.latency_ms,
                status="completed",
            )
            session.add(record)
        else:
            existing.title = title
            existing.description = description
            existing.category = result.vertical
            existing.risk_score = result.risk_score
            existing.is_high_risk = is_high_risk
            existing.geos = geos_csv
            existing.red_flags_json = red_flags_json
            existing.reasoning = result.reasoning
            existing.provider = result.provider
            existing.latency_ms = result.latency_ms
            existing.status = "completed"
        session.commit()

    alert_sent = False
    if is_high_risk and cfg.alert_webhook_url:
        alert_payload = {
            "offer_id": offer_id,
            "title": title,
            "category": result.vertical,
            "risk_score": result.risk_score,
            "red_flags": result.red_flags,
        }
        try:
            sender(cfg.alert_webhook_url, alert_payload)
            alert_sent = True
        except Exception:
            logger.warning("Failed to deliver fraud alert webhook for offer_id=%s", offer_id)

    return {
        "offer_id": offer_id,
        "category": result.vertical,
        "risk_score": result.risk_score,
        "is_high_risk": is_high_risk,
        "geos": result.target_geos,
        "red_flags": result.red_flags,
        "provider": result.provider,
        "latency_ms": result.latency_ms,
        "alert_sent": alert_sent,
    }


@celery.task(bind=True, name="offer_analyzer.process_affiliate_offer", max_retries=3)
def process_affiliate_offer(self: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """Celery task wrapper that ensures schema exists and processes one offer."""
    try:
        init_db_sync()
        return analyze_and_persist_offer(payload)
    except Exception as exc:
        logger.exception("Offer processing failed for offer_id=%s", payload.get("offer_id"))
        raise self.retry(exc=exc, countdown=min(2**self.request.retries * 5, 60)) from exc
