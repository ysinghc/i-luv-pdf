from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
from typing import Any

import pymupdf as fitz

from app.tools.common import open_pdf_with_password, parse_color, parse_page_spec


def _calc_box_point(
    rect: fitz.Rect, position: str, pad_x: float = 36.0, pad_y: float = 28.0
) -> tuple[float, float, int]:
    """Return (x, y, align) for common named positions."""
    pos = (position or "bottom-center").strip().lower()
    if "left" in pos:
        x = rect.x0 + pad_x
        align = fitz.TEXT_ALIGN_LEFT
    elif "right" in pos:
        x = rect.x1 - pad_x
        align = fitz.TEXT_ALIGN_RIGHT
    else:
        x = (rect.x0 + rect.x1) / 2.0
        align = fitz.TEXT_ALIGN_CENTER

    if "top" in pos:
        y = rect.y0 + pad_y
    elif "center" in pos and "top" not in pos and "bottom" not in pos:
        y = (rect.y0 + rect.y1) / 2.0
    else:
        y = rect.y1 - pad_y
    return x, y, align


def add_page_numbers(
    input_pdf: Path,
    output_pdf: Path,
    position: str = "bottom-center",
    start_number: int = 1,
    fmt: str = "Page {n} of {total}",
    font_size: float = 10.0,
    pages: Any = "all",
    password: str | None = None,
) -> dict[str, Any]:
    doc = open_pdf_with_password(input_pdf, password)
    try:
        total = len(doc)
        targets = parse_page_spec(pages, total)
        start = int(start_number or 1)
        for p in targets:
            page = doc[p - 1]
            label = (fmt or "{n}").replace("{n}", str(start + p - 1)).replace("{total}", str(total))
            box = fitz.Rect(28, 18, page.rect.width - 28, page.rect.height - 18)
            pos = (position or "bottom-center").lower()
            if "top" in pos:
                trect = fitz.Rect(box.x0, 14, box.x1, 38)
            else:
                trect = fitz.Rect(box.x0, page.rect.height - 36, box.x1, page.rect.height - 12)
            align = (
                fitz.TEXT_ALIGN_LEFT
                if "left" in pos
                else fitz.TEXT_ALIGN_RIGHT
                if "right" in pos
                else fitz.TEXT_ALIGN_CENTER
            )
            page.insert_textbox(
                trect,
                label,
                fontsize=float(font_size or 10.0),
                color=(0.25, 0.28, 0.34),
                align=align,
            )
        doc.save(output_pdf, garbage=4, deflate=True)
        return {"pages": len(targets), "position": position, "size_after": output_pdf.stat().st_size}
    finally:
        doc.close()


def add_header_footer(
    input_pdf: Path,
    output_pdf: Path,
    header: str = "",
    footer: str = "",
    font_size: float = 9.5,
    align: str = "center",
    pages: Any = "all",
    password: str | None = None,
) -> dict[str, Any]:
    if not header and not footer:
        raise ValueError("Specify header and/or footer text.")
    doc = open_pdf_with_password(input_pdf, password)
    try:
        targets = parse_page_spec(pages, len(doc))
        align_map = {
            "left": fitz.TEXT_ALIGN_LEFT,
            "center": fitz.TEXT_ALIGN_CENTER,
            "right": fitz.TEXT_ALIGN_RIGHT,
        }
        a_val = align_map.get((align or "center").lower(), fitz.TEXT_ALIGN_CENTER)
        for p in targets:
            page = doc[p - 1]
            w, h = page.rect.width, page.rect.height
            if header:
                page.insert_textbox(
                    fitz.Rect(36, 14, w - 36, 38),
                    header.replace("{n}", str(p)).replace("{total}", str(len(doc))),
                    fontsize=float(font_size or 9.5),
                    color=(0.25, 0.28, 0.34),
                    align=a_val,
                )
            if footer:
                page.insert_textbox(
                    fitz.Rect(36, h - 36, w - 36, h - 12),
                    footer.replace("{n}", str(p)).replace("{total}", str(len(doc))),
                    fontsize=float(font_size or 9.5),
                    color=(0.25, 0.28, 0.34),
                    align=a_val,
                )
        doc.save(output_pdf, garbage=4, deflate=True)
        return {"pages": len(targets), "header": header, "footer": footer, "size_after": output_pdf.stat().st_size}
    finally:
        doc.close()


def add_watermark(
    input_pdf: Path,
    output_pdf: Path,
    text: str = "CONFIDENTIAL",
    image_path: Path | None = None,
    opacity: float = 0.22,
    angle: float = 45.0,
    font_size: float = 44.0,
    color: str = "gray",
    pages: Any = "all",
    password: str | None = None,
) -> dict[str, Any]:
    doc = open_pdf_with_password(input_pdf, password)
    try:
        targets = parse_page_spec(pages, len(doc))
        op = max(0.05, min(1.0, float(opacity or 0.22)))
        col = parse_color(color, (0.45, 0.48, 0.54))

        for p in targets:
            page = doc[p - 1]
            rect = page.rect
            if image_path and image_path.exists():
                wm_w = rect.width * 0.45
                wm_h = rect.height * 0.45
                wm_rect = fitz.Rect(
                    (rect.width - wm_w) / 2,
                    (rect.height - wm_h) / 2,
                    (rect.width + wm_w) / 2,
                    (rect.height + wm_h) / 2,
                )
                page.insert_image(wm_rect, filename=str(image_path), overlay=True)
            else:
                # Use Shape with morph rotation & fill_opacity for clean diagonal watermark
                shape = page.new_shape()
                center = fitz.Point(rect.width / 2.0, rect.height / 2.0)
                text_str = text or "CONFIDENTIAL"
                fsize = float(font_size or 44.0)
                tw = fitz.get_text_length(text_str, fontname="helv", fontsize=fsize)
                origin = fitz.Point(center.x - tw / 2.0, center.y + fsize / 3.0)
                shape.insert_text(
                    origin,
                    text_str,
                    fontname="helv",
                    fontsize=fsize,
                    color=col,
                    morph=(center, fitz.Matrix(float(angle or 45.0))),
                )
                shape.finish(color=col, fill=col, fill_opacity=op, stroke_opacity=op)
                shape.commit(overlay=True)

        doc.save(output_pdf, garbage=4, deflate=True)
        return {"pages": len(targets), "text": text, "size_after": output_pdf.stat().st_size}
    finally:
        doc.close()


def crop_pdf(
    input_pdf: Path,
    output_pdf: Path,
    margin_mm: float = 12.0,
    left_mm: float | None = None,
    top_mm: float | None = None,
    right_mm: float | None = None,
    bottom_mm: float | None = None,
    pages: Any = "all",
    password: str | None = None,
) -> dict[str, Any]:
    mm_to_pt = 2.83464567
    l_pt = float(left_mm if left_mm is not None else margin_mm) * mm_to_pt
    t_pt = float(top_mm if top_mm is not None else margin_mm) * mm_to_pt
    r_pt = float(right_mm if right_mm is not None else margin_mm) * mm_to_pt
    b_pt = float(bottom_mm if bottom_mm is not None else margin_mm) * mm_to_pt

    doc = open_pdf_with_password(input_pdf, password)
    try:
        targets = parse_page_spec(pages, len(doc))
        for p in targets:
            page = doc[p - 1]
            cur = page.cropbox
            new_box = fitz.Rect(
                cur.x0 + l_pt,
                cur.y0 + t_pt,
                max(cur.x0 + l_pt + 36, cur.x1 - r_pt),
                max(cur.y0 + t_pt + 36, cur.y1 - b_pt),
            )
            page.set_cropbox(new_box)
        doc.save(output_pdf, garbage=4, deflate=True)
        return {"pages": len(targets), "size_after": output_pdf.stat().st_size}
    finally:
        doc.close()


def stamp_pdf(
    input_pdf: Path,
    output_pdf: Path,
    label: str = "APPROVED",
    color: str = "red",
    position: str = "top-right",
    pages: Any = "all",
    password: str | None = None,
) -> dict[str, Any]:
    doc = open_pdf_with_password(input_pdf, password)
    try:
        targets = parse_page_spec(pages, len(doc))
        col = parse_color(color, (0.82, 0.12, 0.16))
        stamp_text = (label or "APPROVED").upper()
        for p in targets:
            page = doc[p - 1]
            r = page.rect
            box_w, box_h = 150.0, 42.0
            pos = (position or "top-right").lower()
            x0 = 32.0 if "left" in pos else (r.width - box_w - 32.0 if "right" in pos else (r.width - box_w) / 2.0)
            y0 = 32.0 if "top" in pos else (r.height - box_h - 32.0 if "bottom" in pos else (r.height - box_h) / 2.0)
            srect = fitz.Rect(x0, y0, x0 + box_w, y0 + box_h)
            shape = page.new_shape()
            shape.draw_rect(srect)
            shape.finish(color=col, width=2.2, fill=col, fill_opacity=0.08)
            shape.commit(overlay=True)
            page.insert_textbox(
                fitz.Rect(srect.x0 + 4, srect.y0 + 10, srect.x1 - 4, srect.y1 - 4),
                stamp_text,
                fontsize=15,
                fontname="hebo",
                color=col,
                align=fitz.TEXT_ALIGN_CENTER,
            )
        doc.save(output_pdf, garbage=4, deflate=True)
        return {"pages": len(targets), "label": stamp_text, "size_after": output_pdf.stat().st_size}
    finally:
        doc.close()


def sign_pdf(
    input_pdf: Path,
    output_pdf: Path,
    signer_name: str = "Signed",
    image_path: Path | None = None,
    page: int = -1,
    position: str = "bottom-right",
    include_date: bool = True,
    password: str | None = None,
) -> dict[str, Any]:
    doc = open_pdf_with_password(input_pdf, password)
    try:
        total = len(doc)
        target_page = total if int(page or -1) < 1 else min(total, int(page))
        p = doc[target_page - 1]
        r = p.rect
        box_w, box_h = 190.0, 56.0
        pos = (position or "bottom-right").lower()
        x0 = 36.0 if "left" in pos else (r.width - box_w - 36.0 if "right" in pos else (r.width - box_w) / 2.0)
        y0 = 36.0 if "top" in pos else r.height - box_h - 36.0
        srect = fitz.Rect(x0, y0, x0 + box_w, y0 + box_h)

        if image_path and image_path.exists():
            p.insert_image(srect, filename=str(image_path), overlay=True)
        else:
            shape = p.new_shape()
            shape.draw_rect(srect)
            shape.finish(color=(0.12, 0.31, 0.85), width=1.2, fill=(0.95, 0.97, 1.0), fill_opacity=0.85)
            shape.commit(overlay=True)
            date_line = f"\n{datetime.now().strftime('%Y-%m-%d %H:%M')}" if include_date else ""
            p.insert_textbox(
                fitz.Rect(srect.x0 + 8, srect.y0 + 8, srect.x1 - 8, srect.y1 - 6),
                f"{signer_name}{date_line}",
                fontsize=12,
                fontname="tibo",
                color=(0.08, 0.14, 0.32),
                align=fitz.TEXT_ALIGN_LEFT,
            )
        doc.save(output_pdf, garbage=4, deflate=True)
        return {"page": target_page, "signer": signer_name, "size_after": output_pdf.stat().st_size}
    finally:
        doc.close()


def highlight_pdf(
    input_pdf: Path,
    output_pdf: Path,
    text: str,
    color: str = "yellow",
    pages: Any = "all",
    password: str | None = None,
) -> dict[str, Any]:
    if not text or not text.strip():
        raise ValueError("Provide text to highlight.")
    doc = open_pdf_with_password(input_pdf, password)
    hits = 0
    try:
        targets = parse_page_spec(pages, len(doc))
        col = parse_color(color, (1.0, 0.92, 0.23))
        for p in targets:
            page = doc[p - 1]
            rects = page.search_for(text.strip())
            for r in rects:
                annot = page.add_highlight_annot(r)
                annot.set_colors(stroke=col)
                annot.update()
                hits += 1
        doc.save(output_pdf, garbage=4, deflate=True)
        return {"matches": hits, "query": text, "size_after": output_pdf.stat().st_size}
    finally:
        doc.close()


def redact_pdf(
    input_pdf: Path,
    output_pdf: Path,
    terms: list[str] | str | None = None,
    patterns: list[str] | None = None,
    pages: Any = "all",
    password: str | None = None,
) -> dict[str, Any]:
    doc = open_pdf_with_password(input_pdf, password)
    term_list: list[str] = []
    if isinstance(terms, str) and terms.strip():
        term_list = [t.strip() for t in terms.split(",") if t.strip()]
    elif isinstance(terms, list):
        term_list = [str(t).strip() for t in terms if str(t).strip()]

    regex_map = {
        "email": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
        "phone": r"(?:\+?\d[\d\s\-().]{7,}\d)",
        "ssn": r"\b\d{3}-\d{2}-\d{4}\b",
    }
    redactions = 0
    try:
        targets = parse_page_spec(pages, len(doc))
        for p in targets:
            page = doc[p - 1]
            all_terms = list(term_list)
            if patterns:
                txt = page.get_text("text") or ""
                for pat_name in patterns:
                    rx = regex_map.get(pat_name.lower())
                    if rx:
                        all_terms.extend(re.findall(rx, txt))
            for t in set(all_terms):
                for r in page.search_for(t):
                    page.add_redact_annot(r, fill=(0, 0, 0))
                    redactions += 1
            if redactions > 0:
                page.apply_redactions()
        doc.save(output_pdf, garbage=4, deflate=True)
        return {"redactions": redactions, "size_after": output_pdf.stat().st_size}
    finally:
        doc.close()


def edit_pdf(
    input_pdf: Path,
    output_pdf: Path,
    find_text: str | None = None,
    replace_text: str | None = None,
    add_text: str | None = None,
    page: int = 1,
    x: float = 72.0,
    y: float = 72.0,
    font_size: float | None = None,
    color: str = "black",
    password: str | None = None,
) -> dict[str, Any]:
    doc = open_pdf_with_password(input_pdf, password)
    edits = 0
    try:
        col = parse_color(color, (0.08, 0.09, 0.11))
        if find_text and replace_text is not None:
            for p_obj in doc:
                rects = p_obj.search_for(find_text)
                if not rects:
                    continue
                # Detect original span font size before redacting
                detected_size = float(font_size or 11.0)
                if font_size is None:
                    for b in p_obj.get_text("dict").get("blocks", []):
                        for ln in b.get("lines", []):
                            for sp in ln.get("spans", []):
                                if find_text in sp.get("text", ""):
                                    detected_size = float(sp.get("size", 11.0))
                                    break

                placements: list[tuple[float, float]] = []
                for r in rects:
                    p_obj.add_redact_annot(r, fill=(1, 1, 1))
                    new_w = fitz.get_text_length(
                        replace_text, fontname="helv", fontsize=detected_size
                    )
                    ins_x = r.x0
                    max_right = p_obj.rect.width - 36.0
                    if ins_x + new_w > max_right:
                        ins_x = max(36.0, max_right - new_w)
                    baseline_y = r.y1 - detected_size * 0.2
                    placements.append((ins_x, baseline_y))
                    edits += 1
                p_obj.apply_redactions()
                for ins_x, baseline_y in placements:
                    p_obj.insert_text(
                        fitz.Point(ins_x, baseline_y),
                        replace_text,
                        fontname="helv",
                        fontsize=detected_size,
                        color=col,
                    )
            if edits == 0 and not add_text:
                raise ValueError(f"Could not find text {find_text!r} in the PDF.")
        if add_text:
            target_idx = max(0, min(len(doc) - 1, int(page or 1) - 1))
            p_obj = doc[target_idx]
            p_obj.insert_text(
                fitz.Point(float(x or 72.0), float(y or 72.0)),
                add_text,
                fontsize=float(font_size or 12.0),
                color=col,
            )
            edits += 1
        if edits == 0 and not (find_text or add_text):
            raise ValueError("Provide find_text/replace_text or add_text to edit PDF.")
        doc.save(output_pdf, garbage=4, deflate=True)
        return {"edits": edits, "size_after": output_pdf.stat().st_size}
    finally:
        doc.close()
