"""Typed multilingual ad creative and banner generator."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel

from services.common.llm import LLMClient, get_llm_client


class GeneratedCreative(BaseModel):
    """Metadata for a single localized generated banner asset."""

    language: str
    ad_copy: str
    image_path: str


class CreativeGenerator:
    """Generates localized ad copy via LLMClient and renders preview banners."""

    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self._llm = llm_client or get_llm_client()

    def generate_creatives(
        self,
        offer_text: str,
        output_dir: Path | str = "output_banners",
    ) -> list[GeneratedCreative]:
        """Generate EN/ES/RU ad copy and save preview banner PNGs."""
        copy = self._llm.generate_ad_copy(offer_text)
        target_dir = Path(output_dir)
        target_dir.mkdir(parents=True, exist_ok=True)

        localized = (
            ("English", copy.english),
            ("Spanish", copy.spanish),
            ("Russian", copy.russian),
        )
        font = ImageFont.load_default()
        results: list[GeneratedCreative] = []

        for language, text in localized:
            img = Image.new("RGB", (800, 800), color=(35, 62, 92))
            draw = ImageDraw.Draw(img)
            safe_ascii = text.encode("ascii", "ignore").decode("ascii").strip() or language
            draw.rectangle((40, 40, 760, 760), outline=(255, 215, 0), width=4)
            draw.text((64, 340), f"[{language}]", fill=(255, 215, 0), font=font)
            draw.text((64, 390), safe_ascii[:85], fill=(245, 247, 250), font=font)

            img_path = target_dir / f"banner_{language.lower()}.png"
            img.save(img_path)
            results.append(
                GeneratedCreative(
                    language=language,
                    ad_copy=text,
                    image_path=str(img_path),
                )
            )
        return results
