"""Banner compliance moderation with zero-key heuristic mode and optional vision API."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from services.common.config import Settings, get_settings

_SUSPICIOUS_FILENAME_TERMS: tuple[tuple[str, str], ...] = (
    ("scam", "Suspicious banner filename suggests deceptive ad creative"),
    ("celebrity", "Potential unauthorized celebrity likeness"),
    ("elon", "Potential unauthorized celebrity likeness"),
    ("before_after", "Prohibited before/after health transformation creative"),
    ("explicit", "Potential adult or explicit visual content"),
)


class BannerModerationResult(BaseModel):
    """Structured compliance decision for a creative image asset."""

    image_path: str
    is_compliant: bool
    flags: list[str] = Field(default_factory=list)
    reason: str
    provider: str


class VisionModerator:
    """Moderates ad banners against common network compliance policies."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._client: Any | None = None

    def _get_groq_client(self) -> Any:
        if self._client is None:
            from groq import Groq

            self._client = Groq(api_key=self._settings.groq_api_key)
        return self._client

    def analyze_banner(self, image_path: str | Path) -> BannerModerationResult:
        """Analyze a creative image using heuristic checks or optional Groq Vision."""
        path = Path(image_path)
        if self._settings.llm_provider == "groq" and self._settings.groq_api_key and path.exists():
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            response = self._get_groq_client().chat.completions.create(
                model="llama-3.2-11b-vision-preview",
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": (
                                    "Inspect this ad banner for unauthorized celebrity faces, "
                                    "before/after claims, or explicit content. Return JSON: "
                                    '{"is_compliant": bool, "flags": [str], "reason": str}.'
                                ),
                            },
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/png;base64,{encoded}"},
                            },
                        ],
                    }
                ],
                response_format={"type": "json_object"},
            )
            data = json.loads(response.choices[0].message.content)
            return BannerModerationResult(
                image_path=str(path),
                is_compliant=bool(data.get("is_compliant", True)),
                flags=[str(f) for f in data.get("flags", [])],
                reason=str(data.get("reason", "")),
                provider="groq-vision",
            )

        lowered_name = path.name.lower()
        flags = [reason for term, reason in _SUSPICIOUS_FILENAME_TERMS if term in lowered_name]
        is_compliant = not flags
        reason = flags[0] if flags else "No policy violations detected by heuristic scan."
        return BannerModerationResult(
            image_path=str(path),
            is_compliant=is_compliant,
            flags=flags,
            reason=reason,
            provider="mock-heuristic",
        )
