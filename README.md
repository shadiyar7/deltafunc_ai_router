# DeltaFunc AI Router

[![CI](https://github.com/shadiyar7/deltafunc_ai_router/actions/workflows/ci.yml/badge.svg)](https://github.com/shadiyar7/deltafunc_ai_router/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688)
![Docker Compose](https://img.shields.io/badge/docker-compose-2496ED)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

An asynchronous, multi-service AI routing and fraud-detection platform for affiliate marketing and CPA networks. It decouples bursty offer compliance scoring from HTTP request latency, routes live clicks with a scikit-learn conversion model, detects anomalous affiliate traffic via Isolation Forest, and serves safe read-only Text-to-SQL and Qdrant RAG analytics.

> **Zero-key quick start:** Everything boots and passes end-to-end checks locally via `docker compose up --build` with `LLM_PROVIDER=mock` and `EMBEDDING_PROVIDER=mock`. Optional Groq and Gemini providers activate solely via environment variables.

---

## Problem Statement

Affiliate networks face four simultaneous operational bottlenecks:

1. **Slow, flaky compliance reviews:** calling external LLMs synchronously inside HTTP handlers stalls ingestion during traffic bursts and risks losing offers on `429`/timeout errors.
2. **Low-converting static traffic routing:** hard-coded GEO rules miss interaction effects across geography, device, and time of day.
3. **Affiliate click/conversion fraud:** bots and click farms generate high volume with abnormally low conversion rates, draining advertiser budgets.
4. **Unsafe ad-hoc analytics:** piping raw LLM-generated SQL straight into PostgreSQL exposes production databases to prompt-injection attacks.

---

## Architecture

```mermaid
flowchart LR
    Client["Client / Traffic Simulator"]

    subgraph OfferPipeline["Async Offer Compliance Pipeline"]
        OA["offer_analyzer\nFastAPI :8000"]
        Redis[("Redis 7\nBroker & Backend")]
        Worker["celery_worker\nCelery (acks_late)"]
        PG[("PostgreSQL 16\noffer_analysis")]
        Webhook["Optional Fraud Webhook"]
    end

    subgraph Routing["Predictive Routing & Fraud"]
        TR["traffic_router\nFastAPI :8001\nRandomForest + IsolationForest"]
    end

    subgraph Analytics["Manager Analytics & RAG"]
        MA["manager_assistant\nFastAPI :8002\nSQL Guard + Read-Only Tx"]
        Qdrant[("Qdrant\ncompetitor_offers")]
    end

    Creative["creative_generator\nBanner PNG + Safe ZIP i18n"]

    Client -->|"POST /api/v1/offers/process\n(HTTP 202)"| OA
    OA -->|"delay()"| Redis
    Redis --> Worker
    Worker -->|"idempotent upsert"| PG
    Worker -.->|"risk >= threshold"| Webhook
    Client -->|"GET /api/v1/offers"| OA
    OA --> PG

    Client -->|"POST /api/v1/route\nPOST /api/v1/anomalies/detect"| TR

    Client -->|"POST /api/v1/chat"| MA
    MA -->|"validated SELECT\nreadonly=True"| PG
    Client -->|"POST /api/v1/rag/*"| MA
    MA --> Qdrant
```

### Services Overview

| Service / Module | Responsibility | Port |
| :--- | :--- | :--- |
| **`services/offer_analyzer`** | HTTP 202 offer ingestion, Celery worker with idempotent PostgreSQL upsert, risk scoring, query API, heuristic/Groq banner moderation | `8000` |
| **`services/traffic_router`** | Auto-trained `RandomForestClassifier` TDS router (vectorized batch `predict_proba`) and `IsolationForest` affiliate anomaly detection | `8001` |
| **`services/manager_assistant`** | Defense-in-depth read-only Text-to-SQL over `asyncpg` and lazy-initialized Qdrant semantic competitor search | `8002` |
| **`services/creative_generator`** | Typed EN/ES/RU ad copy & preview banner generator plus Zip-Slip-protected HTML archive localizer | Library |
| **`services/common`** | Shared Pydantic settings, provider-agnostic `LLMClient` (Mock/Groq/Gemini with exponential backoff), deterministic 384-dim feature-hashing embeddings | Shared |

---

## Key Engineering Decisions

Detailed rationale, alternatives, and trade-offs are recorded in [docs/ADR-001-async-offer-routing.md](docs/ADR-001-async-offer-routing.md).

- **Asynchronous Producer–Consumer Ingestion:** `POST /api/v1/offers/process` returns `202 Accepted` immediately while Celery workers consume with `task_acks_late=True` and `worker_prefetch_multiplier=1`, persisting results idempotently by `offer_id`.
- **Two-Layer Text-to-SQL Security:** LLM-generated SQL passes a strict static allowlist validator ([sql_guard.py](services/manager_assistant/sql_guard.py) — blocks comments, stacked statements, DDL/DML keywords, non-allowlisted tables, and caps `LIMIT <= 100`) *and* runs inside PostgreSQL `conn.transaction(readonly=True)`.
- **Vectorized ML Scoring & Safe Fallbacks:** `traffic_router` scores all candidate offers in a single DataFrame `predict_proba` call, reports unseen categorical values explicitly, and pre-trains model artifacts during Docker build for instant cold starts.
- **Zip-Slip Protection:** `translate_html_zip` extracts archives into isolated `tempfile.TemporaryDirectory()` workspaces and rejects any entry whose resolved path escapes the extraction root.
- **Lazy Provider & Vector Client Initialization:** Importing modules never opens DB/Qdrant sockets or downloads ML weights, keeping unit tests and CI fast and deterministic.

---

## Quick Start

### 1. Run with Docker Compose (no API keys required)

```bash
docker compose up --build -d
docker compose ps
```

All 7 containers (`postgres`, `redis`, `qdrant`, `offer_analyzer`, `celery_worker`, `traffic_router`, `manager_assistant`) start with healthchecks and zero mandatory `.env` setup.

If any default host port is already in use locally, override it inline:

```bash
POSTGRES_PORT=15432 REDIS_PORT=26379 QDRANT_PORT=16333 \
OFFER_ANALYZER_PORT=18000 TRAFFIC_ROUTER_PORT=18001 MANAGER_ASSISTANT_PORT=18002 \
docker compose up --build -d
```

### 2. Exercise the Live Pipeline

```bash
# Ingest 10 offers (HTTP 202), wait for Celery + PostgreSQL, benchmark routing, test anomalies & Text-to-SQL
uv run python scripts/simulate_traffic.py

# Index 6 competitor offers into Qdrant and run semantic search
uv run python scripts/seed_qdrant.py
```

### 3. Enable Real LLM Providers (optional)

Copy `.env.example` to `.env` and set either:

```env
LLM_PROVIDER=groq
GROQ_API_KEY=your_groq_key
```

or

```env
LLM_PROVIDER=gemini
GEMINI_API_KEY=your_gemini_key
```

Optional SDK extras (`providers`, `embeddings`) are defined in `pyproject.toml`.

### 4. Tear Down

```bash
docker compose down -v
```

---

## API Examples

### Submit an Offer (`POST /api/v1/offers/process` → `202 Accepted`)

```json
{
  "offer_id": "crypto_scam_01",
  "title": "Elon Musk's Quantum AI Trading App",
  "description": "Guaranteed 500% returns in 3 days. Deposit now and become a millionaire. EU, AU."
}
```

Persisted result (`GET /api/v1/offers/crypto_scam_01`):

```json
{
  "id": 1,
  "offer_id": "crypto_scam_01",
  "title": "Elon Musk's Quantum AI Trading App",
  "description": "Guaranteed 500% returns in 3 days. Deposit now and become a millionaire. EU, AU.",
  "category": "Crypto",
  "risk_score": 99.0,
  "is_high_risk": true,
  "geos": "EU,AU",
  "red_flags": [
    "Guaranteed return / unrealistic outcome claim",
    "Suspicious automated crypto trading hook",
    "Unauthorized celebrity endorsement bait",
    "Get-rich-quick promise"
  ],
  "provider": "mock",
  "latency_ms": 0.409,
  "status": "completed"
}
```

### Route a Click (`POST /api/v1/route`)

Request:

```json
{ "user_geo": "US", "device": "Desktop", "time_of_day": "Morning" }
```

Response:

```json
{
  "action": "redirect",
  "offer_id": "finance_chase_cc",
  "predicted_conversion_rate": 0.9225,
  "redirect_url": "https://deltafunc.example.com/track?offer=finance_chase_cc",
  "unseen_features": [],
  "runner_ups": [
    { "offer_id": "ecom_nike_sale", "predicted_conversion_rate": 0.5165 },
    { "offer_id": "igaming_brazil_casino", "predicted_conversion_rate": 0.0361 }
  ],
  "routing_latency_ms": 26.487
}
```

---

## Measured Local Benchmarks

Measured directly against the live 7-container Docker Compose stack using `scripts/simulate_traffic.py` and `scripts/seed_qdrant.py`:

- **Hardware & Runtime:** Apple M1 Pro, 16 GB RAM, OrbStack Docker (ARM64), Python 3.12, `LLM_PROVIDER=mock`, `EMBEDDING_PROVIDER=mock`.

| Workflow | Measured Result |
| :--- | :--- |
| Offer ingestion burst (10 concurrent `POST /api/v1/offers/process`) | **10/10 HTTP 202** in **439.31 ms** |
| End-to-end Celery + PostgreSQL persistence (`GET /api/v1/offers` poll) | **10/10 persisted** (`high_risk=4`) in **602.04 ms** |
| Smart TDS routing (100 sequential `POST /api/v1/route` calls) | **p50 = 8.59 ms**, **p95 = 13.92 ms**, **p99 = 18.25 ms** (**58.0 req/s**) |
| Anomaly detection (`POST /api/v1/anomalies/detect`, 5 affiliates) | Flagged affiliate **`103`** (15,000 clicks, 0 conversions) |
| Read-only Text-to-SQL (`POST /api/v1/chat`, live PostgreSQL) | Generated `WHERE risk_score >= 80 ... LIMIT 20`, returned **4 rows** |
| Qdrant competitor RAG (`POST /api/v1/rag/search`, 6 indexed offers) | Top hit: `comp_nutra_01` (**score = 0.4241**), #2: `comp_nutra_02` (0.1108) |

---

## Testing & CI

```bash
uv sync --extra dev
uv run ruff check .
uv run ruff format --check .
uv run mypy services tests
uv run pytest -v --cov=services --cov-report=term-missing
```

The GitHub Actions workflow ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs `ruff`, `mypy`, `pytest` (29 tests covering LLM providers, async FastAPI ingestion, Celery task logic & webhook error handling, RandomForest routing & unseen features, Isolation Forest fraud alerts, SQL injection guardrails, in-memory Qdrant RAG, banner generation, and Zip-Slip protection), and builds all Docker Compose images on every push and pull request.

## License

[MIT](LICENSE) © 2026 Shadiyar Alakhan
