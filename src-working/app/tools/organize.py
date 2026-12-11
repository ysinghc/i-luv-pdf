from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pymupdf as fitz

from app.tools.common import open_pdf_with_password, parse_page_spec


def extract_pages(
    input_pdf: Path,
    output_pdf: Path,
    pages_to_keep: list[int],
    password: str | None = None,
) -> dict[str, Any]:
    doc = open_pdf_with_password(input_pdf, password)
    try:
        total = len(doc)
        to_keep = sorted(set(p for p in pages_to_keep if 1 <= p <= total))
        if not to_keep:
            raise ValueError(f"None of the requested pages exist in {total}-page PDF.")
        out_doc = fitz.open()
        try:
            for p in to_keep:
                out_doc.insert_pdf(doc, from_page=p - 1, to_page=p - 1)
            out_doc.save(output_pdf, garbage=4, deflate=True)
        finally:
            out_doc.close()
        return {
            "pages_before": total,
            "pages_after": len(to_keep),
            "kept_pages": to_keep,
            "size_before": input_pdf.stat().st_size,
            "size_after": output_pdf.stat().st_size,
        }
    finally:
        doc.close()


def remove_pages(
    input_pdf: Path,
    output_pdf: Path,
    pages_to_remove: list[int],
    password: str | None = None,
) -> dict[str, Any]:
    doc = open_pdf_with_password(input_pdf, password)
    try:
        total = len(doc)
        to_remove = sorted(set(p for p in pages_to_remove if 1 <= p <= total))
        if not to_remove:
            raise ValueError(f"None of the requested pages exist in {total}-page PDF.")
        if len(to_remove) >= total:
            raise ValueError(f"Cannot remove all {total} pages; at least 1 must remain.")
        keep_indices = [i for i in range(total) if (i + 1) not in to_remove]
        out_doc = fitz.open()
        try:
            for idx in keep_indices:
                out_doc.insert_pdf(doc, from_page=idx, to_page=idx)
            out_doc.save(output_pdf, garbage=4, deflate=True)
        finally:
            out_doc.close()
        return {
            "pages_before": total,
            "pages_after": len(keep_indices),
            "removed_pages": to_remove,
            "size_before": input_pdf.stat().st_size,
            "size_after": output_pdf.stat().st_size,
        }
    finally:
        doc.close()


def organize_pdf(
    input_pdf: Path,
    output_pdf: Path,
    order: list[int],
    password: str | None = None,
) -> dict[str, Any]:
    doc = open_pdf_with_password(input_pdf, password)
    try:
        total = len(doc)
        valid_order = [int(p) for p in order if 1 <= int(p) <= total]
        if not valid_order:
            raise ValueError(f"Invalid page order {order!r} for {total}-page PDF.")
        # Append any pages omitted so organize reorders without silently losing pages unless explicit
        seen = set(valid_order)
        for p in range(1, total + 1):
            if p not in seen:
                valid_order.append(p)
        out_doc = fitz.open()
        try:
            for p in valid_order:
                out_doc.insert_pdf(doc, from_page=p - 1, to_page=p - 1)
            out_doc.save(output_pdf, garbage=4, deflate=True)
        finally:
            out_doc.close()
        return {
            "pages_before": total,
            "pages_after": len(valid_order),
            "order": valid_order,
            "size_before": input_pdf.stat().st_size,
            "size_after": output_pdf.stat().st_size,
        }
    finally:
        doc.close()


def reverse_pages(
    input_pdf: Path,
    output_pdf: Path,
    password: str | None = None,
) -> dict[str, Any]:
    doc = open_pdf_with_password(input_pdf, password)
    try:
        total = len(doc)
        order = list(range(total, 0, -1))
    finally:
        doc.close()
    return organize_pdf(input_pdf, output_pdf, order, password=password)


def duplicate_pages(
    input_pdf: Path,
    output_pdf: Path,
    pages: Any,
    copies: int = 1,
    password: str | None = None,
) -> dict[str, Any]:
    copies = max(1, min(10, int(copies or 1)))
    doc = open_pdf_with_password(input_pdf, password)
    try:
        total = len(doc)
        targets = set(parse_page_spec(pages, total))
        out_doc = fitz.open()
        try:
            for idx in range(total):
                out_doc.insert_pdf(doc, from_page=idx, to_page=idx)
                if (idx + 1) in targets:
                    for _ in range(copies):
                        out_doc.insert_pdf(doc, from_page=idx, to_page=idx)
            out_doc.save(output_pdf, garbage=4, deflate=True)
            pages_after = len(out_doc)
        finally:
            out_doc.close()
        return {
            "pages_before": total,
            "pages_after": pages_after,
            "duplicated_pages": sorted(targets),
            "copies": copies,
            "size_before": input_pdf.stat().st_size,
            "size_after": output_pdf.stat().st_size,
        }
    finally:
        doc.close()


def rotate_pdf(
    input_pdf: Path,
    output_pdf: Path,
    angle: int = 90,
    pages: Any = "all",
    password: str | None = None,
) -> dict[str, Any]:
    norm_angle = int(angle or 90) % 360
    if norm_angle not in (90, 180, 270):
        norm_angle = 90
    doc = open_pdf_with_password(input_pdf, password)
    try:
        total = len(doc)
        targets = parse_page_spec(pages, total)
        for p in targets:
            page = doc[p - 1]
            page.set_rotation((page.rotation + norm_angle) % 360)
        doc.save(output_pdf, garbage=4, deflate=True)
        return {
            "pages_before": total,
            "pages_after": total,
            "rotated_pages": targets,
            "angle": norm_angle,
            "size_before": input_pdf.stat().st_size,
            "size_after": output_pdf.stat().st_size,
        }
    finally:
        doc.close()


def merge_pdfs(
    pdf_paths: list[Path],
    output_pdf: Path,
    password: str | None = None,
) -> dict[str, Any]:
    if len(pdf_paths) < 2:
        raise ValueError("Upload at least 2 PDFs to merge.")
    out_doc = fitz.open()
    total_sources = 0
    try:
        for p in pdf_paths:
            src = open_pdf_with_password(p, password)
            try:
                out_doc.insert_pdf(src)
                total_sources += 1
            finally:
                src.close()
        out_doc.save(output_pdf, garbage=4, deflate=True)
        page_count = len(out_doc)
    finally:
        out_doc.close()
    return {
        "merged_files": total_sources,
        "pages_after": page_count,
        "size_after": output_pdf.stat().st_size,
    }


def add_pages(
    base_pdf: Path,
    donor_pdf: Path,
    output_pdf: Path,
    pages: Any = "all",
    insert_at: int | None = None,
    password: str | None = None,
) -> dict[str, Any]:
    base = open_pdf_with_password(base_pdf, password)
    donor = open_pdf_with_password(donor_pdf, password)
    try:
        base_total = len(base)
        donor_pages = parse_page_spec(pages, len(donor))
        pos = base_total if insert_at is None else max(0, min(base_total, int(insert_at) - 1))

        out_doc = fitz.open()
        try:
            if pos > 0:
                out_doc.insert_pdf(base, from_page=0, to_page=pos - 1)
            for dp in donor_pages:
                out_doc.insert_pdf(donor, from_page=dp - 1, to_page=dp - 1)
            if pos < base_total:
                out_doc.insert_pdf(base, from_page=pos, to_page=base_total - 1)
            out_doc.save(output_pdf, garbage=4, deflate=True)
            pages_after = len(out_doc)
        finally:
            out_doc.close()
        return {
            "pages_before": base_total,
            "pages_after": pages_after,
            "inserted_pages": donor_pages,
            "insert_at": pos + 1,
            "size_before": base_pdf.stat().st_size,
            "size_after": output_pdf.stat().st_size,
        }
    finally:
        donor.close()
        base.close()


def split_pdf(
    input_pdf: Path,
    out_dir: Path,
    mode: str = "each_page",
    every_n: int = 1,
    ranges: list[str] | str | None = None,
    prefix: str = "split",
    password: str | None = None,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = open_pdf_with_password(input_pdf, password)
    parts: list[dict[str, Any]] = []
    try:
        total = len(doc)
        chunks: list[list[int]] = []

        if ranges:
            range_list = ranges if isinstance(ranges, list) else [x.strip() for x in str(ranges).split(";") if x.strip()]
            if len(range_list) == 1 and "," in range_list[0]:
                range_list = [x.strip() for x in range_list[0].split(",") if x.strip()]
            for r in range_list:
                chunks.append(parse_page_spec(r, total))
        elif mode == "every_n" or int(every_n or 1) > 1:
            n = max(1, int(every_n or 1))
            for i in range(1, total + 1, n):
                chunks.append(list(range(i, min(total, i + n - 1) + 1)))
        else:
            for i in range(1, total + 1):
                chunks.append([i])

        for idx, page_nums in enumerate(chunks, 1):
            sub = fitz.open()
            try:
                for p in page_nums:
                    sub.insert_pdf(doc, from_page=p - 1, to_page=p - 1)
                fname = f"{prefix}_part{idx:02d}.pdf"
                fpath = out_dir / fname
                sub.save(fpath, garbage=4, deflate=True)
                parts.append(
                    {
                        "filename": fname,
                        "path": fpath,
                        "pages": page_nums,
                        "size_bytes": fpath.stat().st_size,
                    }
                )
            finally:
                sub.close()

        zip_name = f"{prefix}_split_pdfs.zip"
        zip_path = out_dir / zip_name
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in parts:
                zf.write(item["path"], arcname=item["filename"])

        return {
            "total_pages": total,
            "part_count": len(parts),
            "parts": parts,
            "zip_filename": zip_name,
            "zip_path": zip_path,
            "zip_size_bytes": zip_path.stat().st_size,
        }
    finally:
        doc.close()
