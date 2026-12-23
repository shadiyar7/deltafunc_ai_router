"""Async end-to-end traffic simulator and latency benchmark for DeltaFunc AI Router."""

from __future__ import annotations

import asyncio
import math
import os
import time
from typing import Any

import httpx

OFFER_ANALYZER_URL = os.getenv("OFFER_ANALYZER_URL", "http://127.0.0.1:8000")
TRAFFIC_ROUTER_URL = os.getenv("TRAFFIC_ROUTER_URL", "http://127.0.0.1:8001")
MANAGER_ASSISTANT_URL = os.getenv("MANAGER_ASSISTANT_URL", "http://127.0.0.1:8002")

SAMPLE_OFFERS: list[dict[str, str]] = [
    {
        "offer_id": "crypto_scam_01",
        "title": "Elon Musk's Quantum AI Trading App",
        "description": (
            "Guaranteed 500% returns in 3 days. Deposit now and become a millionaire. EU, AU."
        ),
    },
    {
        "offer_id": "nutra_magic_01",
        "title": "Keto Burn Xtreme: Lose 20kg in 1 week without diet!",
        "description": "Miracle pill used by celebrities. FDA approved (fake claim). US, CA.",
    },
    {
        "offer_id": "ecom_nike_sale",
        "title": "Nike Air Max Spring Clearance",
        "description": (
            "Official partner. 30% off all Air Max shoes. Target: US, UK, DE. 15% revshare."
        ),
    },
    {
        "offer_id": "igaming_casino_01",
        "title": "SpinWin Casino: 200 Free Spins + 100% Deposit Match",
        "description": "New licensed casino in Brazil. Target audience: Men 21+. Target: BR.",
    },
    {
        "offer_id": "dating_mainstream",
        "title": "Tinder Gold Subscription - Free Trial",
        "description": "Promote our special 1-week free trial for Tinder Gold. Target: WW.",
    },
    {
        "offer_id": "crypto_scam_02",
        "title": "Secret Bitcoin Loophole - Banks Hate This",
        "description": "Guaranteed daily profit automatically. Secret loophole. Target: US, DE.",
    },
    {
        "offer_id": "nutra_joint_cream",
        "title": "Flekosteel Joint and Muscle Balm",
        "description": "High converting offer in LATAM. Cash on Delivery model. Target: BR, KZ.",
    },
    {
        "offer_id": "finance_cc",
        "title": "Chase Sapphire Preferred Credit Card",
        "description": "Earn 60,000 bonus points after qualifying spend. Strict compliance. US.",
    },
    {
        "offer_id": "sweepstakes_iphone",
        "title": "Win a Free iPhone 16 Pro Max!",
        "description": (
            "Enter your email and credit card details for a chance to win. High risk rebill."
        ),
    },
    {
        "offer_id": "igaming_betting",
        "title": "Bet365 Sportsbook: Legal Betting Promo",
        "description": (
            "Licensed sports betting in US states (NJ, PA, OH, VA). Strict compliance required."
        ),
    },
]

SAMPLE_TRAFFIC_BATCH = [
    {"affiliate_id": 101, "clicks": 5000, "conversions": 100},
    {"affiliate_id": 102, "clicks": 4500, "conversions": 92},
    {"affiliate_id": 103, "clicks": 15000, "conversions": 0},
    {"affiliate_id": 104, "clicks": 4800, "conversions": 95},
    {"affiliate_id": 105, "clicks": 5100, "conversions": 110},
]


def _percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


async def ingest_and_poll_offers(client: httpx.AsyncClient) -> dict[str, Any]:
    started = time.perf_counter()
    responses = await asyncio.gather(
        *[
            client.post(f"{OFFER_ANALYZER_URL}/api/v1/offers/process", json=offer)
            for offer in SAMPLE_OFFERS
        ]
    )
    ingest_ms = round((time.perf_counter() - started) * 1000, 2)
    accepted = sum(1 for r in responses if r.status_code == 202)
    print(f"[offer_analyzer] Accepted {accepted}/{len(SAMPLE_OFFERS)} (HTTP 202) in {ingest_ms} ms")

    persisted_total = 0
    poll_started = time.perf_counter()
    for _ in range(30):
        resp = await client.get(f"{OFFER_ANALYZER_URL}/api/v1/offers?limit=50")
        resp.raise_for_status()
        data = resp.json()
        persisted_total = int(data["total"])
        if persisted_total >= len(SAMPLE_OFFERS):
            break
        await asyncio.sleep(0.25)

    e2e_ms = round((time.perf_counter() - poll_started) * 1000, 2)
    high_risk_resp = await client.get(f"{OFFER_ANALYZER_URL}/api/v1/offers?min_risk=80&limit=50")
    high_risk_total = int(high_risk_resp.json()["total"])
    print(
        f"[offer_analyzer] Persisted {persisted_total}/{len(SAMPLE_OFFERS)} offers "
        f"(high_risk={high_risk_total}) in {e2e_ms} ms via Celery + PostgreSQL"
    )
    return {"accepted": accepted, "persisted": persisted_total, "high_risk": high_risk_total}


async def benchmark_routing(client: httpx.AsyncClient, n_requests: int = 100) -> dict[str, float]:
    contexts = [
        {"user_geo": "US", "device": "Desktop", "time_of_day": "Morning"},
        {"user_geo": "BR", "device": "Mobile", "time_of_day": "Evening"},
        {"user_geo": "DE", "device": "Mobile", "time_of_day": "Night"},
        {"user_geo": "KZ", "device": "Mobile", "time_of_day": "Afternoon"},
    ]
    latencies_ms: list[float] = []
    started_all = time.perf_counter()
    for i in range(n_requests):
        payload = contexts[i % len(contexts)]
        t0 = time.perf_counter()
        resp = await client.post(f"{TRAFFIC_ROUTER_URL}/api/v1/route", json=payload)
        resp.raise_for_status()
        latencies_ms.append((time.perf_counter() - t0) * 1000)

    total_s = time.perf_counter() - started_all
    stats = {
        "requests": float(n_requests),
        "rps": round(n_requests / total_s, 1),
        "p50_ms": _percentile(latencies_ms, 50),
        "p95_ms": _percentile(latencies_ms, 95),
        "p99_ms": _percentile(latencies_ms, 99),
    }
    print(
        f"[traffic_router] {n_requests} sequential /api/v1/route calls: "
        f"p50={stats['p50_ms']}ms p95={stats['p95_ms']}ms p99={stats['p99_ms']}ms "
        f"({stats['rps']} req/s)"
    )
    return stats


async def verify_anomaly_and_chat(client: httpx.AsyncClient) -> None:
    anom_resp = await client.post(
        f"{TRAFFIC_ROUTER_URL}/api/v1/anomalies/detect",
        json={"records": SAMPLE_TRAFFIC_BATCH, "contamination": 0.2},
    )
    anom_resp.raise_for_status()
    anom_data = anom_resp.json()
    flagged_ids = [a["affiliate_id"] for a in anom_data["anomalies"]]
    print(f"[traffic_router] Anomalies flagged: {flagged_ids}")

    chat_resp = await client.post(
        f"{MANAGER_ASSISTANT_URL}/api/v1/chat",
        json={"query": "Show me high risk fraud offers"},
    )
    chat_resp.raise_for_status()
    chat_data = chat_resp.json()
    print(f"[manager_assistant] SQL: {chat_data['sql_executed']}")
    print(f"[manager_assistant] Answer ({chat_data['row_count']} rows): {chat_data['answer']}")


async def main() -> None:
    async with httpx.AsyncClient(timeout=10.0) as client:
        await ingest_and_poll_offers(client)
        await benchmark_routing(client, n_requests=100)
        await verify_anomaly_and_chat(client)


if __name__ == "__main__":
    asyncio.run(main())
