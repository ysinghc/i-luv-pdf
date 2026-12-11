from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pymupdf as fitz


def format_bytes(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def open_pdf_with_password(pdf_path: Path, password: str | None = None) -> fitz.Document:
    doc = fitz.open(pdf_path)
    if doc.needs_pass:
        if not password or not doc.authenticate(password):
            doc.close()
            raise ValueError("PDF is password-protected; provide the correct password.")
    return doc


def parse_page_spec(spec: Any, total_pages: int) -> list[int]:
    """Parse 1-based page numbers from list[int], 'all', or range string like '1, 3-5, last'."""
    if total_pages <= 0:
        raise ValueError("Document has no pages.")

    if spec is None or (isinstance(spec, str) and spec.strip().lower() in ("", "all", "*")):
        return list(range(1, total_pages + 1))

    pages: set[int] = set()
    if isinstance(spec, int):
        pages.add(spec)
    elif isinstance(spec, list):
        for item in spec:
            if isinstance(item, int):
                pages.add(item)
            elif isinstance(item, str):
                pages.update(parse_page_spec(item, total_pages))
    elif isinstance(spec, str):
        text = spec.strip().lower()
        if text in ("odd", "odd pages", "odd numbered", "odd numbered pages"):
            return list(range(1, total_pages + 1, 2))
        if text in ("even", "even pages", "even numbered", "even numbered pages"):
            even = list(range(2, total_pages + 1, 2))
            if not even:
                raise ValueError(f"No even pages exist in a {total_pages}-page PDF.")
            return even
        m_first = re.fullmatch(r"first\s+(\d+)(?:\s+pages?)?", text)
        if m_first:
            n = min(total_pages, max(1, int(m_first.group(1))))
            return list(range(1, n + 1))
        m_last = re.fullmatch(r"last\s+(\d+)(?:\s+pages?)?", text)
        if m_last:
            n = min(total_pages, max(1, int(m_last.group(1))))
            return list(range(total_pages - n + 1, total_pages + 1))

        text = text.replace("last", str(total_pages)).replace("end", str(total_pages))
        text = text.replace("first", "1")
        text = re.sub(r"(\d+)\s*(?:to|\.\.)\s*(\d+)", r"\1-\2", text)
        for part in re.split(r"[,;\s]+", text):
            part = part.strip()
            if not part:
                continue
            if "-" in part:
                bounds = part.split("-", 1)
                if len(bounds) == 2 and bounds[0].isdigit() and bounds[1].isdigit():
                    start, end = int(bounds[0]), int(bounds[1])
                    if start > end:
                        start, end = end, start
                    for p in range(start, end + 1):
                        pages.add(p)
            elif part.isdigit():
                pages.add(int(part))
    else:
        raise ValueError(f"Unsupported page specification: {spec!r}")

    valid = sorted(p for p in pages if 1 <= p <= total_pages)
    if not valid:
        raise ValueError(
            f"No valid pages in specification {spec!r} for a {total_pages}-page PDF."
        )
    return valid


def inspect_pdf(
    pdf_path: Path,
    thumbs_dir: Path,
    orig_page_map: list[int] | None = None,
    password: str | None = None,
) -> dict[str, Any]:
    thumbs_dir.mkdir(parents=True, exist_ok=True)
    for old in thumbs_dir.glob("page_*.png"):
        old.unlink(missing_ok=True)

    doc = open_pdf_with_password(pdf_path, password)
    pages_info: list[dict[str, Any]] = []
    try:
        for idx in range(len(doc)):
            page = doc[idx]
            rect = page.rect
            raw_text = page.get_text("text") or ""
            snippet = " ".join(raw_text.split())[:180]

            scale = min(1.0, 240.0 / max(rect.width, rect.height, 1.0))
            scale = max(scale, 0.25)
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            thumb_name = f"page_{idx + 1}.png"
            pix.save(thumbs_dir / thumb_name)

            orig_num = (
                orig_page_map[idx]
                if orig_page_map and idx < len(orig_page_map)
                else idx + 1
            )
            pages_info.append(
                {
                    "page_number": idx + 1,
                    "orig_page_number": orig_num,
                    "width_pt": round(float(rect.width), 1),
                    "height_pt": round(float(rect.height), 1),
                    "text_snippet": snippet,
                    "thumb_name": thumb_name,
                }
            )
        return {
            "page_count": len(doc),
            "size_bytes": pdf_path.stat().st_size,
            "pages": pages_info,
        }
    finally:
        doc.close()


def parse_color(color: Any, default: tuple[float, float, float] = (0.12, 0.31, 0.85)) -> tuple[float, float, float]:
    named = {
        "red": (0.82, 0.12, 0.16),
        "crimson": (0.75, 0.08, 0.22),
        "blue": (0.12, 0.31, 0.85),
        "green": (0.08, 0.50, 0.24),
        "black": (0.08, 0.09, 0.11),
        "gray": (0.45, 0.48, 0.54),
        "grey": (0.45, 0.48, 0.54),
        "yellow": (1.0, 0.92, 0.23),
        "orange": (0.92, 0.45, 0.08),
    }
    if isinstance(color, str):
        c = color.strip().lower()
        if c in named:
            return named[c]
        if c.startswith("#") and len(c) == 7:
            try:
                r = int(c[1:3], 16) / 255.0
                g = int(c[3:5], 16) / 255.0
                b = int(c[5:7], 16) / 255.0
                return (r, g, b)
            except ValueError:
                pass
    return default
