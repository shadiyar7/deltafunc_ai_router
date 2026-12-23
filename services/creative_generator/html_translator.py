"""Safe HTML landing-page archive localizer with Zip-Slip path traversal protection."""

from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path

from bs4 import BeautifulSoup, Tag


def _safe_extract_zip(zip_path: Path, destination: Path) -> None:
    """Extract ZIP members only after verifying each resolves inside destination."""
    dest_root = destination.resolve()
    with zipfile.ZipFile(zip_path, "r") as archive:
        for member in archive.infolist():
            target_path = (dest_root / member.filename).resolve()
            if not target_path.is_relative_to(dest_root):
                raise ValueError(f"Unsafe ZIP entry path detected: {member.filename}")
        archive.extractall(dest_root)


def translate_html_zip(
    zip_path: str | Path,
    target_language: str,
    output_zip_path: str | Path,
) -> Path:
    """Extract an HTML archive safely, prefix localized titles/headings, and re-pack it."""
    source = Path(zip_path)
    output = Path(output_zip_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    lang_tag = target_language.strip().upper()

    with tempfile.TemporaryDirectory(prefix="deltafunc_i18n_") as tmp_dir:
        extract_root = Path(tmp_dir)
        _safe_extract_zip(source, extract_root)

        for html_file in extract_root.rglob("*.html"):
            soup = BeautifulSoup(html_file.read_text(encoding="utf-8"), "html.parser")
            if soup.title and soup.title.string:
                soup.title.string = f"[{lang_tag}] {soup.title.string.strip()}"
            heading = soup.find("h1")
            if isinstance(heading, Tag) and heading.string:
                heading.string = f"[{lang_tag}] {heading.string.strip()}"
            html_file.write_text(str(soup), encoding="utf-8")

        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as out_zip:
            for item in sorted(extract_root.rglob("*")):
                if item.is_file():
                    out_zip.write(item, arcname=item.relative_to(extract_root))

    return output
