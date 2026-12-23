"""Tests for creative banner generator and Zip-Slip safe HTML translator."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from services.common.llm import MockLLMClient
from services.creative_generator.generator import CreativeGenerator
from services.creative_generator.html_translator import translate_html_zip


def test_creative_generator_writes_banners(tmp_path: Path, mock_llm: MockLLMClient) -> None:
    generator = CreativeGenerator(llm_client=mock_llm)
    results = generator.generate_creatives("Nike Air Max 30% off", output_dir=tmp_path)
    assert len(results) == 3
    for item in results:
        path = Path(item.image_path)
        assert path.exists()
        assert path.stat().st_size > 0


def test_translate_html_zip_localizes_title_and_h1(tmp_path: Path) -> None:
    src_zip = tmp_path / "landing_en.zip"
    out_zip = tmp_path / "landing_es.zip"
    with zipfile.ZipFile(src_zip, "w") as zf:
        zf.writestr(
            "index.html", "<html><head><title>Promo</title></head><body><h1>Save</h1></body></html>"
        )

    result = translate_html_zip(src_zip, "es", out_zip)
    assert result.exists()
    with zipfile.ZipFile(result, "r") as zf:
        html = zf.read("index.html").decode("utf-8")
    assert "[ES] Promo" in html
    assert "[ES] Save" in html


def test_translate_html_zip_blocks_zip_slip(tmp_path: Path) -> None:
    malicious_zip = tmp_path / "evil.zip"
    out_zip = tmp_path / "out.zip"
    with zipfile.ZipFile(malicious_zip, "w") as zf:
        zf.writestr("../../outside.txt", "pwned")

    with pytest.raises(ValueError, match="Unsafe ZIP entry path"):
        translate_html_zip(malicious_zip, "es", out_zip)
