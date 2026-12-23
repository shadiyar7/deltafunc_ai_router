"""Lazy-initialized Qdrant vector store for competitor offer semantic search (RAG)."""

from __future__ import annotations

import hashlib
from typing import Any

from pydantic import BaseModel, Field
from qdrant_client import QdrantClient
from qdrant_client.http.models import Distance, PointStruct, VectorParams

from services.common.config import Settings, get_settings
from services.common.embeddings import EmbeddingProvider, get_embedding_provider


class CompetitorOffer(BaseModel):
    """Competitor affiliate offer document indexed into Qdrant."""

    offer_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=500)
    category: str = Field(default="General", max_length=64)
    geos: list[str] = Field(default_factory=lambda: ["WW"])
    payout: str = Field(default="")
    description: str = Field(default="")


class CompetitorSearchHit(BaseModel):
    """Semantic search result returned from Qdrant."""

    offer_id: str
    title: str
    category: str
    geos: list[str]
    payout: str
    score: float


def _stable_point_id(offer_id: str) -> int:
    """Convert an arbitrary offer_id string into a deterministic positive 63-bit integer ID."""
    digest = hashlib.blake2b(offer_id.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") & ((1 << 63) - 1)


class CompetitorOfferRAG:
    """Manages indexing and cosine similarity retrieval for competitor offers."""

    def __init__(
        self,
        *,
        client: QdrantClient | None = None,
        embedder: EmbeddingProvider | None = None,
        collection_name: str | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._collection = collection_name or self._settings.qdrant_collection
        self._embedder = embedder or get_embedding_provider(self._settings)
        self._client = client

    def _get_client(self) -> QdrantClient:
        if self._client is None:
            self._client = QdrantClient(
                host=self._settings.qdrant_host,
                port=self._settings.qdrant_port,
            )
        return self._client

    def ensure_collection(self) -> None:
        """Create the vector collection if it does not exist yet."""
        client = self._get_client()
        if not client.collection_exists(self._collection):
            client.create_collection(
                collection_name=self._collection,
                vectors_config=VectorParams(
                    size=self._embedder.dimension,
                    distance=Distance.COSINE,
                ),
            )

    def upsert_offers(self, offers: list[CompetitorOffer]) -> int:
        """Embed and upsert competitor offers into Qdrant."""
        if not offers:
            return 0
        self.ensure_collection()
        client = self._get_client()
        points = [
            PointStruct(
                id=_stable_point_id(offer.offer_id),
                vector=self._embedder.embed(
                    f"{offer.title} {offer.category} {' '.join(offer.geos)} {offer.description}"
                ),
                payload={
                    "offer_id": offer.offer_id,
                    "title": offer.title,
                    "category": offer.category,
                    "geos": offer.geos,
                    "payout": offer.payout,
                    "description": offer.description,
                },
            )
            for offer in offers
        ]
        client.upsert(collection_name=self._collection, points=points)
        return len(points)

    def search(self, query: str, limit: int = 5) -> list[CompetitorSearchHit]:
        """Return top-k semantically similar competitor offers."""
        self.ensure_collection()
        client = self._get_client()
        vector = self._embedder.embed(query)
        response = client.query_points(
            collection_name=self._collection,
            query=vector,
            limit=limit,
        )
        hits: list[CompetitorSearchHit] = []
        for point in response.points:
            payload: dict[str, Any] = point.payload or {}
            hits.append(
                CompetitorSearchHit(
                    offer_id=str(payload.get("offer_id", "")),
                    title=str(payload.get("title", "")),
                    category=str(payload.get("category", "General")),
                    geos=[str(g) for g in payload.get("geos", [])],
                    payout=str(payload.get("payout", "")),
                    score=round(float(point.score), 4),
                )
            )
        return hits
