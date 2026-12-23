"""Integration tests for Offer Analyzer FastAPI endpoints, worker logic, and vision."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session, sessionmaker

from services.common.config import Settings
from services.common.llm import MockLLMClient
from services.offer_analyzer.src.api import app, get_task_dispatcher
from services.offer_analyzer.src.database import get_async_session
from services.offer_analyzer.src.tasks import analyze_and_persist_offer
from services.offer_analyzer.vision_moderator import VisionModerator


def test_analyze_and_persist_triggers_webhook_for_high_risk(
    sync_session_factory: sessionmaker[Session],
    mock_llm: MockLLMClient,
) -> None:
    delivered: list[tuple[str, dict[str, Any]]] = []
    settings = Settings(
        llm_provider="mock",
        fraud_risk_threshold=80.0,
        alert_webhook_url="https://hooks.example.test/fraud",
    )

    result = analyze_and_persist_offer(
        {
            "offer_id": "crypto_scam_01",
            "title": "Elon Musk Quantum AI Trading",
            "description": "Guaranteed 500% returns! Become a millionaire.",
        },
        llm_client=mock_llm,
        session_factory=sync_session_factory,
        settings=settings,
        webhook_sender=lambda url, payload: delivered.append((url, payload)),
    )

    assert result["is_high_risk"] is True
    assert result["alert_sent"] is True
    assert len(delivered) == 1
    assert delivered[0][0] == "https://hooks.example.test/fraud"
    assert delivered[0][1]["offer_id"] == "crypto_scam_01"

    # Safe offer should persist without firing the fraud webhook.
    safe_result = analyze_and_persist_offer(
        {
            "offer_id": "ecom_clean_01",
            "title": "Nike Air Max Clearance",
            "description": "Official partner sale. US, DE.",
        },
        llm_client=mock_llm,
        session_factory=sync_session_factory,
        settings=settings,
        webhook_sender=lambda url, payload: delivered.append((url, payload)),
    )
    assert safe_result["is_high_risk"] is False
    assert safe_result["alert_sent"] is False
    assert len(delivered) == 1


def test_analyze_and_persist_handles_webhook_failure_gracefully(
    sync_session_factory: sessionmaker[Session],
    mock_llm: MockLLMClient,
) -> None:
    def failing_sender(_url: str, _payload: dict[str, Any]) -> None:
        raise RuntimeError("webhook down")

    settings = Settings(
        llm_provider="mock",
        fraud_risk_threshold=80.0,
        alert_webhook_url="https://hooks.example.test/fail",
    )
    result = analyze_and_persist_offer(
        {
            "offer_id": "scam_02",
            "title": "Secret Bitcoin Loophole - Banks Hate This",
            "description": "Guaranteed millionaire profit.",
        },
        llm_client=mock_llm,
        session_factory=sync_session_factory,
        settings=settings,
        webhook_sender=failing_sender,
    )
    assert result["is_high_risk"] is True
    assert result["alert_sent"] is False


async def test_offer_analyzer_api_end_to_end(
    async_session_factory: async_sessionmaker[AsyncSession],
    sync_session_factory: sessionmaker[Session],
    mock_llm: MockLLMClient,
) -> None:
    dispatched: list[dict[str, Any]] = []

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with async_session_factory() as session:
            yield session

    def override_dispatcher():
        def _dispatch(payload: dict[str, Any]) -> str:
            dispatched.append(payload)
            return "task-abc-123"

        return _dispatch

    app.dependency_overrides[get_async_session] = override_session
    app.dependency_overrides[get_task_dispatcher] = override_dispatcher
    try:
        # Pre-seed an analyzed offer in the async DB via SQLAlchemy.
        from services.offer_analyzer.src.database import OfferAnalysis

        async with async_session_factory() as session:
            session.add(
                OfferAnalysis(
                    offer_id="seeded_01",
                    title="Keto Burn Xtreme",
                    description="Miracle pill fake claim",
                    category="Nutra",
                    risk_score=92.5,
                    is_high_risk=True,
                    geos="US",
                    red_flags_json='["Unsubstantiated health miracle claim"]',
                    reasoning="Multiple scam signals",
                    provider="mock",
                    latency_ms=0.2,
                    status="completed",
                )
            )
            await session.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            health = await client.get("/health")
            assert health.status_code == 200
            assert health.json()["status"] == "ok"

            post_resp = await client.post(
                "/api/v1/offers/process",
                json={
                    "offer_id": "new_offer_01",
                    "title": "New Affiliate Offer",
                    "description": "US, CA",
                },
            )
            assert post_resp.status_code == 202
            assert post_resp.json()["task_id"] == "task-abc-123"
            assert len(dispatched) == 1

            list_resp = await client.get("/api/v1/offers?min_risk=80")
            assert list_resp.status_code == 200
            assert list_resp.json()["total"] == 1
            assert list_resp.json()["items"][0]["offer_id"] == "seeded_01"

            detail = await client.get("/api/v1/offers/seeded_01")
            assert detail.status_code == 200
            assert detail.json()["category"] == "Nutra"

            missing = await client.get("/api/v1/offers/does-not-exist")
            assert missing.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_vision_moderator_heuristics() -> None:
    moderator = VisionModerator(Settings(llm_provider="mock"))
    flagged = moderator.analyze_banner("output_banners/crypto_scam_elon.png")
    assert flagged.is_compliant is False
    assert len(flagged.flags) >= 1

    clean = moderator.analyze_banner("output_banners/nike_spring_sale.png")
    assert clean.is_compliant is True
    assert clean.flags == []
