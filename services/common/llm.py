"""Structured LLM client protocol with deterministic mock, Groq, and Gemini providers."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, Field

from services.common.config import Settings, get_settings

T = TypeVar("T")

_SCAM_SIGNALS: tuple[tuple[str, float, str], ...] = (
    ("guaranteed", 35.0, "Guaranteed return / unrealistic outcome claim"),
    ("quantum ai", 28.0, "Suspicious automated crypto trading hook"),
    ("elon musk", 30.0, "Unauthorized celebrity endorsement bait"),
    ("millionaire", 25.0, "Get-rich-quick promise"),
    ("loophole", 28.0, "Deceptive 'secret loophole' wording"),
    ("banks hate", 20.0, "Clickbait financial hook"),
    ("miracle pill", 30.0, "Unsubstantiated health miracle claim"),
    ("fake claim", 35.0, "Fabricated regulatory approval claim"),
    ("fda approved", 15.0, "Health regulatory claim requiring manual verification"),
    ("lose 20kg", 28.0, "Unrealistic rapid weight-loss claim"),
    ("credit card details", 25.0, "High-risk sweepstakes card capture"),
    ("rebill", 25.0, "Recurring rebill subscription risk"),
    ("free iphone", 22.0, "Incentivized sweepstakes bait"),
)

_VERTICAL_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Crypto", ("bitcoin", "crypto", "trading", "blockchain", "quantum ai")),
    ("Nutra", ("keto", "weight", "pill", "balm", "joint", "muscle", "diet", "health")),
    ("iGaming", ("casino", "spins", "sportsbook", "betting", "bet ", "deposit match")),
    ("Finance", ("credit card", "loan", "bank", "bonus points", "mortgage")),
    ("Sweepstakes", ("iphone", "win a free", "giveaway", "sweepstake", "rebill")),
    ("Dating", ("tinder", "dating", "singles", "match")),
    ("E-commerce", ("nike", "shoes", "clearance", "store", "revshare", "air max")),
)

_KNOWN_GEOS: frozenset[str] = frozenset(
    {
        "US",
        "UK",
        "GB",
        "DE",
        "FR",
        "ES",
        "IT",
        "CA",
        "AU",
        "EU",
        "BR",
        "LATAM",
        "WW",
        "NJ",
        "PA",
        "OH",
        "VA",
        "KZ",
        "PL",
    }
)


class OfferClassificationResult(BaseModel):
    """Structured LLM output for affiliate offer compliance and fraud scoring."""

    vertical: str
    risk_score: float = Field(ge=0.0, le=100.0)
    is_high_risk: bool
    target_geos: list[str] = Field(default_factory=list)
    red_flags: list[str] = Field(default_factory=list)
    reasoning: str
    provider: str
    model: str
    latency_ms: float = Field(ge=0.0)
    estimated_cost_usd: float = Field(ge=0.0)


class CreativeCopyResult(BaseModel):
    """Structured multilingual ad copy output."""

    english: str
    spanish: str
    russian: str
    provider: str
    latency_ms: float = Field(ge=0.0)


class LLMClient(Protocol):
    """Provider-agnostic interface for structured AI operations."""

    provider_name: str

    def classify_offer(self, title: str, description: str) -> OfferClassificationResult:
        """Classify offer vertical and assign a fraud risk score."""
        ...

    def generate_sql(self, question: str, schema_description: str) -> str:
        """Translate a natural-language analytics question into a read-only SQL query."""
        ...

    def summarize_sql_result(
        self,
        question: str,
        sql: str,
        rows: list[dict[str, Any]],
    ) -> str:
        """Summarize query output for an affiliate manager."""
        ...

    def generate_ad_copy(self, offer_text: str) -> CreativeCopyResult:
        """Generate localized short-form ad copy in EN, ES, and RU."""
        ...


def _with_retries(fn: Callable[[], T], max_attempts: int = 3, base_delay: float = 0.25) -> T:
    """Execute an external LLM call with bounded exponential backoff."""
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except Exception as exc:
            last_error = exc
            if attempt == max_attempts:
                break
            time.sleep(base_delay * (2 ** (attempt - 1)))
    assert last_error is not None
    raise last_error


def _extract_geos(text: str) -> list[str]:
    tokens = re.findall(r"\b[A-Z]{2,5}\b", text)
    geos: list[str] = []
    for token in tokens:
        if token in _KNOWN_GEOS and token not in geos:
            geos.append(token)
    return geos or ["WW"]


def _detect_vertical(text_lower: str) -> str:
    for vertical, keywords in _VERTICAL_KEYWORDS:
        if any(keyword in text_lower for keyword in keywords):
            return vertical
    return "General"


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


class MockLLMClient:
    """Deterministic zero-key LLM implementation for local dev, Docker, and CI."""

    provider_name = "mock"
    model_name = "deterministic-heuristic-v1"

    def __init__(self, risk_threshold: float = 80.0) -> None:
        self._risk_threshold = risk_threshold

    def classify_offer(self, title: str, description: str) -> OfferClassificationResult:
        started = time.perf_counter()
        combined = f"{title} {description}"
        combined_lower = combined.lower()

        vertical = _detect_vertical(combined_lower)
        geos = _extract_geos(combined)

        base_risk = {
            "Crypto": 22.0,
            "Sweepstakes": 30.0,
            "Nutra": 18.0,
            "iGaming": 20.0,
            "Finance": 10.0,
            "Dating": 8.0,
            "E-commerce": 6.0,
            "General": 12.0,
        }[vertical]

        red_flags: list[str] = []
        risk = base_risk
        for phrase, weight, reason in _SCAM_SIGNALS:
            if phrase in combined_lower:
                risk += weight
                red_flags.append(reason)

        if "licensed" in combined_lower or "official partner" in combined_lower:
            risk = max(risk - 8.0, 4.0)
        if "strict compliance" in combined_lower:
            risk = max(risk - 5.0, 4.0)

        risk_score = round(min(max(risk, 0.0), 99.0), 1)
        is_high_risk = risk_score >= self._risk_threshold

        if red_flags:
            reasoning = (
                f"Classified as {vertical} with {len(red_flags)} risk indicator(s): "
                + "; ".join(red_flags[:3])
                + "."
            )
        else:
            reasoning = (
                f"Classified as {vertical} with standard promotional language and no high-risk "
                "compliance triggers."
            )

        elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
        return OfferClassificationResult(
            vertical=vertical,
            risk_score=risk_score,
            is_high_risk=is_high_risk,
            target_geos=geos,
            red_flags=red_flags,
            reasoning=reasoning,
            provider=self.provider_name,
            model=self.model_name,
            latency_ms=elapsed_ms,
            estimated_cost_usd=0.0,
        )

    def generate_sql(self, question: str, schema_description: str) -> str:  # noqa: ARG002
        q = question.lower()
        if "high risk" in q or "fraud" in q or "scam" in q or "risky" in q:
            return (
                "SELECT offer_id, title, category, risk_score, geos "
                "FROM offer_analysis "
                "WHERE risk_score >= 80 "
                "ORDER BY risk_score DESC "
                "LIMIT 20"
            )
        if "average" in q or "avg" in q or "summary" in q or "by category" in q:
            return (
                "SELECT category, COUNT(*) AS offer_count, "
                "ROUND(AVG(risk_score)::numeric, 2) AS avg_risk_score "
                "FROM offer_analysis "
                "GROUP BY category "
                "ORDER BY avg_risk_score DESC "
                "LIMIT 20"
            )
        if "crypto" in q:
            return (
                "SELECT offer_id, title, risk_score, geos "
                "FROM offer_analysis "
                "WHERE category = 'Crypto' "
                "ORDER BY risk_score DESC "
                "LIMIT 20"
            )
        if "nutra" in q:
            return (
                "SELECT offer_id, title, risk_score, geos "
                "FROM offer_analysis "
                "WHERE category = 'Nutra' "
                "ORDER BY risk_score DESC "
                "LIMIT 20"
            )
        return (
            "SELECT offer_id, title, category, risk_score, geos "
            "FROM offer_analysis "
            "ORDER BY risk_score DESC "
            "LIMIT 20"
        )

    def summarize_sql_result(
        self,
        question: str,
        sql: str,  # noqa: ARG002
        rows: list[dict[str, Any]],
    ) -> str:
        if not rows:
            return f"No matching records found for: {question}"
        top = rows[0]
        if "avg_risk_score" in top:
            highlights = ", ".join(
                f"{r.get('category')}: {r.get('offer_count')} offers (avg risk {r.get('avg_risk_score')})"
                for r in rows[:3]
            )
            return f"Category breakdown across {len(rows)} vertical(s) — {highlights}."
        titles = ", ".join(f"{r.get('offer_id')} ({r.get('risk_score')})" for r in rows[:3])
        return f"Found {len(rows)} offer(s) matching your query. Top results: {titles}."

    def generate_ad_copy(self, offer_text: str) -> CreativeCopyResult:
        started = time.perf_counter()
        short = offer_text.strip()[:90]
        elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
        return CreativeCopyResult(
            english=f"Limited-time offer: {short} Claim yours now.",
            spanish=f"Oferta por tiempo limitado: {short} Aprovecha ahora.",
            russian=f"Ограниченное предложение: {short} Успейте забрать.",
            provider=self.provider_name,
            latency_ms=elapsed_ms,
        )


class GroqLLMClient:
    """Groq API client using lazy SDK imports and structured JSON responses."""

    provider_name = "groq"

    def __init__(self, api_key: str, model: str, risk_threshold: float = 80.0) -> None:
        if not api_key:
            raise ValueError("GROQ_API_KEY is required when LLM_PROVIDER=groq")
        self._api_key = api_key
        self._model = model
        self._risk_threshold = risk_threshold
        self._client: Any | None = None

    def _get_client(self) -> Any:
        if self._client is None:
            from groq import Groq

            self._client = Groq(api_key=self._api_key)
        return self._client

    def _chat_json(self, prompt: str) -> tuple[dict[str, Any], float, float]:
        client = self._get_client()
        started = time.perf_counter()
        response = _with_retries(
            lambda: client.chat.completions.create(
                model=self._model,
                messages=[
                    {"role": "system", "content": "Return strictly valid JSON only."},
                    {"role": "user", "content": prompt},
                ],
                response_format={"type": "json_object"},
                temperature=0.1,
            )
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        usage = getattr(response, "usage", None)
        tokens = (getattr(usage, "total_tokens", 0) or 0) if usage else 0
        estimated_cost = round(tokens * 0.0000006, 6)
        payload = json.loads(_strip_json_fences(response.choices[0].message.content))
        return payload, elapsed_ms, estimated_cost

    def _chat_text(self, prompt: str) -> str:
        client = self._get_client()
        response = _with_retries(
            lambda: client.chat.completions.create(
                model=self._model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
            )
        )
        return str(response.choices[0].message.content).strip()

    def classify_offer(self, title: str, description: str) -> OfferClassificationResult:
        prompt = (
            "Classify this affiliate marketing offer and return JSON with keys: "
            "vertical (string), risk_score (float 0-100), target_geos (list of strings), "
            "red_flags (list of strings), reasoning (string).\n"
            f"Title: {title}\nDescription: {description}"
        )
        data, latency_ms, cost = self._chat_json(prompt)
        score = float(data.get("risk_score", 0.0))
        return OfferClassificationResult(
            vertical=str(data.get("vertical", "General")),
            risk_score=min(max(score, 0.0), 100.0),
            is_high_risk=score >= self._risk_threshold,
            target_geos=[str(g) for g in data.get("target_geos", [])],
            red_flags=[str(f) for f in data.get("red_flags", [])],
            reasoning=str(data.get("reasoning", "")),
            provider=self.provider_name,
            model=self._model,
            latency_ms=latency_ms,
            estimated_cost_usd=cost,
        )

    def generate_sql(self, question: str, schema_description: str) -> str:
        prompt = (
            "Return ONLY a single PostgreSQL read-only SELECT query answering the question. "
            "Do not use markdown code fences.\n"
            f"Schema:\n{schema_description}\nQuestion: {question}"
        )
        return self._chat_text(prompt)

    def summarize_sql_result(
        self,
        question: str,
        sql: str,  # noqa: ARG002
        rows: list[dict[str, Any]],
    ) -> str:
        prompt = (
            f"Question: {question}\nRows: {json.dumps(rows[:20], default=str)}\n"
            "Write a concise 1-2 sentence executive answer."
        )
        return self._chat_text(prompt)

    def generate_ad_copy(self, offer_text: str) -> CreativeCopyResult:
        prompt = (
            "Create one punchy Facebook ad copy and translate it. "
            "Return JSON with keys: english, spanish, russian.\n"
            f"Offer: {offer_text}"
        )
        data, latency_ms, _ = self._chat_json(prompt)
        return CreativeCopyResult(
            english=str(data.get("english", "")),
            spanish=str(data.get("spanish", "")),
            russian=str(data.get("russian", "")),
            provider=self.provider_name,
            latency_ms=latency_ms,
        )


class GeminiLLMClient:
    """Google Gemini client using lazy google-genai SDK imports."""

    provider_name = "gemini"

    def __init__(self, api_key: str, model: str, risk_threshold: float = 80.0) -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY is required when LLM_PROVIDER=gemini")
        self._api_key = api_key
        self._model = model
        self._risk_threshold = risk_threshold
        self._client: Any | None = None

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self._api_key)
        return self._client

    def _generate(self, prompt: str) -> tuple[str, float]:
        client = self._get_client()
        started = time.perf_counter()
        response = _with_retries(
            lambda: client.models.generate_content(model=self._model, contents=prompt)
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        return str(response.text).strip(), elapsed_ms

    def classify_offer(self, title: str, description: str) -> OfferClassificationResult:
        prompt = (
            "Return strictly valid JSON with keys: vertical, risk_score (0-100), "
            "target_geos (array), red_flags (array), reasoning (string).\n"
            f"Title: {title}\nDescription: {description}"
        )
        raw, latency_ms = self._generate(prompt)
        data = json.loads(_strip_json_fences(raw))
        score = float(data.get("risk_score", 0.0))
        return OfferClassificationResult(
            vertical=str(data.get("vertical", "General")),
            risk_score=min(max(score, 0.0), 100.0),
            is_high_risk=score >= self._risk_threshold,
            target_geos=[str(g) for g in data.get("target_geos", [])],
            red_flags=[str(f) for f in data.get("red_flags", [])],
            reasoning=str(data.get("reasoning", "")),
            provider=self.provider_name,
            model=self._model,
            latency_ms=latency_ms,
            estimated_cost_usd=0.0,
        )

    def generate_sql(self, question: str, schema_description: str) -> str:
        prompt = (
            "Return ONLY a single PostgreSQL read-only SELECT query with no markdown fences.\n"
            f"Schema:\n{schema_description}\nQuestion: {question}"
        )
        raw, _ = self._generate(prompt)
        return raw

    def summarize_sql_result(
        self,
        question: str,
        sql: str,  # noqa: ARG002
        rows: list[dict[str, Any]],
    ) -> str:
        prompt = (
            f"Question: {question}\nRows: {json.dumps(rows[:20], default=str)}\n"
            "Write a concise 1-2 sentence executive answer."
        )
        raw, _ = self._generate(prompt)
        return raw

    def generate_ad_copy(self, offer_text: str) -> CreativeCopyResult:
        prompt = (
            "Return strictly valid JSON with keys: english, spanish, russian. "
            f"Write short Facebook ad copy for: {offer_text}"
        )
        raw, latency_ms = self._generate(prompt)
        data = json.loads(_strip_json_fences(raw))
        return CreativeCopyResult(
            english=str(data.get("english", "")),
            spanish=str(data.get("spanish", "")),
            russian=str(data.get("russian", "")),
            provider=self.provider_name,
            latency_ms=latency_ms,
        )


def get_llm_client(settings: Settings | None = None) -> LLMClient:
    """Create the configured LLM client; defaults to zero-key MockLLMClient."""
    cfg = settings or get_settings()
    if cfg.llm_provider == "groq":
        return GroqLLMClient(
            api_key=cfg.groq_api_key,
            model=cfg.groq_model,
            risk_threshold=cfg.fraud_risk_threshold,
        )
    if cfg.llm_provider == "gemini":
        return GeminiLLMClient(
            api_key=cfg.gemini_api_key,
            model=cfg.gemini_model,
            risk_threshold=cfg.fraud_risk_threshold,
        )
    return MockLLMClient(risk_threshold=cfg.fraud_risk_threshold)
