# ADR-001: Asynchronous Offer Ingestion, Read-Only Text-to-SQL, and Zero-Key Provider Abstraction

- **Status:** Accepted
- **Date:** 2026-12-23
- **Context:** `deltafunc_ai_router`

## Context

Affiliate traffic platforms process bursts of incoming offers, real-time click-routing requests, and natural-language analytics queries from affiliate managers. The initial prototype had three architectural weaknesses:

1. Calling external LLMs synchronously inside HTTP request handlers ties up API workers and exposes callers to unpredictable third-party latency and rate limits (`429` / timeouts).
2. The manager assistant concatenated LLM-generated SQL directly into `asyncpg.fetch(...)` using hardcoded credentials — allowing prompt-injection attacks to run destructive DDL/DML or exfiltrate unrelated tables.
3. Importing service modules required live API keys, a running Qdrant server, and downloading heavy embedding models before a single unit test or container healthcheck could run.

## Decisions

### 1. Producer–Consumer Ingestion (`HTTP 202` + Celery + Redis + PostgreSQL)

- `POST /api/v1/offers/process` validates payloads with Pydantic, dispatches a Celery task to Redis, and immediately returns **`202 Accepted`** with a `task_id`.
- Workers consume tasks with `task_acks_late=True` and `worker_prefetch_multiplier=1` so failed workers do not drop in-flight offers and slow LLM calls do not starve fast jobs.
- Results are upserted idempotently by `offer_id` into PostgreSQL (`offer_analysis`), enabling safe retries without duplicating records.
- High-risk fraud alerts (`risk_score >= FRAUD_RISK_THRESHOLD`) fire an optional webhook; webhook failures are logged without rolling back persisted classification results.

### 2. Defense-in-Depth for Text-to-SQL

LLM output is treated as untrusted input and passes two independent barriers:

1. **Static SQL Guard (`sql_guard.py`):** strips markdown fences, rejects comments (`--`, `/*`), blocks stacked statements (`;`), restricts statements to `SELECT`/`WITH`, rejects write/admin keywords (`DROP`, `DELETE`, `UPDATE`, `INSERT`, `ALTER`, `COPY`, etc.), enforces a strict table allowlist (`offer_analysis`), and caps `LIMIT <= 100`.
2. **Database-Level Read-Only Transaction:** validated queries execute inside `async with conn.transaction(readonly=True):` over environment-configured `asyncpg` connections.

### 3. Provider-Agnostic Structured Outputs & Zero-Key Mock Mode

- All AI calls go through the `LLMClient` protocol returning typed Pydantic models (`OfferClassificationResult`, `CreativeCopyResult`).
- External SDKs (`groq`, `google-genai`, `sentence-transformers`) are lazily imported only when explicitly enabled.
- `LLM_PROVIDER=mock` and `EMBEDDING_PROVIDER=mock` run deterministically with zero API keys or external downloads, enabling reproducible `docker compose up --build` demos and fast CI pipelines.

## Alternatives Considered

- **Synchronous FastAPI LLM calls:** simpler deployment, rejected because p99 LLM latency (2–10s) exhausts concurrency limits during traffic spikes.
- **2-Phase Commit across Redis and PostgreSQL:** rejected as overly complex; Celery late acks plus idempotent upserts provide practical at-least-once delivery with far lower operational overhead.
- **Unrestricted Text-to-SQL with prompt rules only:** rejected because prompt instructions alone cannot reliably prevent prompt-injection SQL tampering.

## Consequences

- Callers must poll `GET /api/v1/offers/{offer_id}` (or list endpoints) for final classification results instead of waiting on the ingestion POST.
- Multi-table analytics queries require explicitly adding safe read-only views/tables to `ALLOWED_TABLES`.
- External provider costs and latency can be swapped via environment variables without changing service code.
