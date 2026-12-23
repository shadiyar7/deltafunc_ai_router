"""Tests for structured LLM providers and deterministic embeddings."""

from __future__ import annotations

import math

import pytest

from services.common.config import Settings
from services.common.embeddings import HashEmbeddingProvider
from services.common.llm import (
    GeminiLLMClient,
    GroqLLMClient,
    MockLLMClient,
    get_llm_client,
)


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_mock_llm_flags_scam_offer(mock_llm: MockLLMClient) -> None:
    result = mock_llm.classify_offer(
        title="Elon Musk's Quantum AI Trading App",
        description="Guaranteed 500% returns in 3 days. Become a millionaire. EU, AU.",
    )
    assert result.vertical == "Crypto"
    assert result.is_high_risk is True
    assert result.risk_score >= 80.0
    assert "EU" in result.target_geos
    assert "AU" in result.target_geos
    assert len(result.red_flags) >= 2
    assert result.provider == "mock"


def test_mock_llm_approves_legitimate_offer(mock_llm: MockLLMClient) -> None:
    result = mock_llm.classify_offer(
        title="Nike Air Max Spring Clearance",
        description="Official partner. 30% off shoes. Target: US, UK, DE.",
    )
    assert result.vertical == "E-commerce"
    assert result.is_high_risk is False
    assert result.risk_score < 30.0
    assert result.target_geos == ["US", "UK", "DE"]


def test_mock_llm_generates_multilingual_ad_copy(mock_llm: MockLLMClient) -> None:
    copy = mock_llm.generate_ad_copy("Nike Air Max 30% off")
    assert "Nike Air Max" in copy.english
    assert "Oferta" in copy.spanish
    assert "Ограниченное" in copy.russian


def test_provider_factory_defaults_to_mock_and_validates_keys() -> None:
    client = get_llm_client(Settings(llm_provider="mock"))
    assert isinstance(client, MockLLMClient)

    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        GroqLLMClient(api_key="", model="llama-3.3-70b-versatile")

    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiLLMClient(api_key="", model="gemini-2.0-flash")


def test_hash_embedding_normalization_and_similarity() -> None:
    embedder = HashEmbeddingProvider(dimension=384)
    v_query = embedder.embed("nutra weight loss keto diet europe")
    v_match = embedder.embed("keto balance diet weight loss supplement europe")
    v_other = embedder.embed("sportsbook live casino football brazil")

    assert len(v_query) == 384
    assert math.isclose(math.sqrt(sum(x * x for x in v_query)), 1.0, rel_tol=1e-5)
    assert _cosine(v_query, v_match) > _cosine(v_query, v_other)
    assert embedder.embed("   ") == [0.0] * 384
