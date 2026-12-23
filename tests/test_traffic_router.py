"""Tests for ML traffic routing (TDS) and Isolation Forest anomaly detection."""

from __future__ import annotations

from pathlib import Path

from httpx import ASGITransport, AsyncClient

from services.traffic_router.anomaly_detector import AffiliateTrafficRecord, TrafficAnomalyDetector
from services.traffic_router.api import app, ensure_artifacts_loaded
from services.traffic_router.train_model import train_and_save_model


def test_train_and_save_model_produces_artifacts(tmp_path: Path) -> None:
    metrics = train_and_save_model(tmp_path, n_samples=600)
    assert metrics["samples"] == 600
    assert (tmp_path / "tds_model.pkl").exists()
    assert (tmp_path / "le_offer.pkl").exists()


async def test_route_endpoint_and_unseen_features(tmp_path: Path) -> None:
    ensure_artifacts_loaded(tmp_path)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        health = await client.get("/health")
        assert health.status_code == 200
        assert health.json()["model_loaded"] is True
        assert health.json()["offers_count"] == 5

        resp = await client.post(
            "/api/v1/route",
            json={"user_geo": "US", "device": "Desktop", "time_of_day": "Morning"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["offer_id"] == "finance_chase_cc"
        assert data["predicted_conversion_rate"] > 0.3
        assert data["routing_latency_ms"] >= 0.0
        assert data["unseen_features"] == []

        unseen = await client.post(
            "/api/v1/route",
            json={"user_geo": "ZZ", "device": "SmartTV", "time_of_day": "Midnight"},
        )
        assert unseen.status_code == 200
        assert len(unseen.json()["unseen_features"]) == 3


async def test_anomaly_detection_flags_bot_traffic() -> None:
    records = [
        AffiliateTrafficRecord(affiliate_id=101, clicks=5000, conversions=100),
        AffiliateTrafficRecord(affiliate_id=102, clicks=4500, conversions=92),
        AffiliateTrafficRecord(affiliate_id=103, clicks=15000, conversions=0),
        AffiliateTrafficRecord(affiliate_id=104, clicks=4800, conversions=95),
        AffiliateTrafficRecord(affiliate_id=105, clicks=5100, conversions=110),
    ]
    detector = TrafficAnomalyDetector(contamination=0.2)
    result = detector.detect(records)
    assert result.flagged_count == 1
    assert result.anomalies[0].affiliate_id == 103
    assert "bot traffic" in result.anomalies[0].reason.lower()

    # Endpoint test
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            "/api/v1/anomalies/detect",
            json={"records": [r.model_dump() for r in records]},
        )
        assert resp.status_code == 200
        assert resp.json()["flagged_count"] == 1
