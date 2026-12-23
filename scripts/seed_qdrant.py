"""Seed sample competitor affiliate offers into Qdrant via Manager Assistant API."""

from __future__ import annotations

import os

import httpx

MANAGER_ASSISTANT_URL = os.getenv("MANAGER_ASSISTANT_URL", "http://127.0.0.1:8002")

COMPETITOR_OFFERS = [
    {
        "offer_id": "comp_nutra_01",
        "title": "Keto Balance Diet Capsules",
        "category": "Nutra",
        "geos": ["DE", "PL", "IT"],
        "payout": "$28 CPA",
        "description": "Cash on delivery weight loss supplement targeting European audiences.",
    },
    {
        "offer_id": "comp_nutra_02",
        "title": "ArthroFlex Joint Support Balm",
        "category": "Nutra",
        "geos": ["BR", "MX", "KZ"],
        "payout": "$19 CPA",
        "description": "Joint pain and mobility relief cream with localized LATAM landing pages.",
    },
    {
        "offer_id": "comp_crypto_01",
        "title": "CoinBridge Exchange Onboarding",
        "category": "Crypto",
        "geos": ["GB", "CA", "EU"],
        "payout": "$240 FTD",
        "description": "Regulated crypto exchange registration with strict KYC compliance.",
    },
    {
        "offer_id": "comp_igaming_01",
        "title": "RioBet Sports & Casino BR",
        "category": "iGaming",
        "geos": ["BR"],
        "payout": "$65 FTD",
        "description": "Evening mobile-first sportsbook and live casino funnel for Brazil.",
    },
    {
        "offer_id": "comp_finance_01",
        "title": "ClearScore Credit Builder Card",
        "category": "Finance",
        "geos": ["US", "UK"],
        "payout": "$95 CPA",
        "description": "Desktop-optimized credit card approval offer with compliant disclosures.",
    },
    {
        "offer_id": "comp_ecom_01",
        "title": "RunGear Pro Sneaker Outlet",
        "category": "E-commerce",
        "geos": ["US", "UK", "DE"],
        "payout": "14% RevShare",
        "description": "Seasonal running shoes clearance campaign for official retail partner.",
    },
]


def main() -> None:
    with httpx.Client(timeout=10.0) as client:
        index_resp = client.post(
            f"{MANAGER_ASSISTANT_URL}/api/v1/rag/offers",
            json={"offers": COMPETITOR_OFFERS},
        )
        index_resp.raise_for_status()
        print("Indexed:", index_resp.json())

        search_resp = client.post(
            f"{MANAGER_ASSISTANT_URL}/api/v1/rag/search",
            json={"query": "Nutra diet weight loss offer Europe", "limit": 3},
        )
        search_resp.raise_for_status()
        print("Top semantic hits:")
        for hit in search_resp.json()["hits"]:
            print(
                f"  - {hit['offer_id']} ({hit['category']}, score={hit['score']}): {hit['title']}"
            )


if __name__ == "__main__":
    main()
