"""Embedding providers with a deterministic zero-download default for Docker and CI."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any, Protocol

from services.common.config import Settings, get_settings

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class EmbeddingProvider(Protocol):
    """Interface for text-to-vector embedding providers."""

    dimension: int

    def embed(self, text: str) -> list[float]:
        """Encode text into a normalized dense vector."""
        ...


class HashEmbeddingProvider:
    """Deterministic feature-hashing embedding over tokens and character trigrams."""

    def __init__(self, dimension: int = 384) -> None:
        if dimension <= 0:
            raise ValueError("dimension must be positive")
        self.dimension = dimension

    def embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dimension
        lowered = text.lower().strip()
        if not lowered:
            return vec

        tokens = _TOKEN_RE.findall(lowered)
        features: list[tuple[str, float]] = [(f"tok:{t}", 2.0) for t in tokens]
        for token in tokens:
            if len(token) >= 3:
                for i in range(len(token) - 2):
                    features.append((f"tri:{token[i : i + 3]}", 0.5))

        for feature, weight in features:
            digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dimension
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[idx] += sign * weight

        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0.0:
            vec = [v / norm for v in vec]
        return vec


class SentenceTransformerProvider:
    """Lazy wrapper around sentence-transformers (optional 'embeddings' extra)."""

    def __init__(self, model_name: str = "all-MiniLM-L6-v2") -> None:
        self._model_name = model_name
        self.dimension = 384
        self._model: Any | None = None

    def _get_model(self) -> Any:
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self._model_name)
        return self._model

    def embed(self, text: str) -> list[float]:
        vector = self._get_model().encode(text, normalize_embeddings=True)
        return [float(x) for x in vector.tolist()]


def get_embedding_provider(settings: Settings | None = None) -> EmbeddingProvider:
    """Return configured embedding provider; defaults to deterministic HashEmbeddingProvider."""
    cfg = settings or get_settings()
    if cfg.embedding_provider == "local":
        return SentenceTransformerProvider()
    return HashEmbeddingProvider(dimension=384)
