from __future__ import annotations

import io
import shutil
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pikepdf
import pymupdf as fitz
from PIL import Image

from app.tools.common import open_pdf_with_password


COMPRESSION_PRESETS: dict[str, tuple[int, int, str]] = {
    "high_quality": (200, 88, "High quality (200 DPI, 88% JPEG)"),
    "less": (200, 88, "High quality (200 DPI, 88% JPEG)"),
    "low": (200, 88, "High quality (200 DPI, 88% JPEG)"),
    "balanced": (144, 72, "Balanced (144 DPI, 72% JPEG)"),
    "recommended": (144, 72, "Balanced (144 DPI, 72% JPEG)"),
    "medium": (144, 72, "Balanced (144 DPI, 72% JPEG)"),
    "extreme": (96, 45, "Extreme compression (96 DPI, 45% JPEG)"),
    "high": (96, 45, "Extreme compression (96 DPI, 45% JPEG)"),
    "max": (96, 45, "Extreme compression (96 DPI, 45% JPEG)"),
}


def compress_pdf(
    input_pdf: Path,
    output_pdf: Path,
    preset: str = "balanced",
    dpi: int | None = None,
    quality: int | None = None,
    rasterize: bool = False,
) -> dict[str, Any]:
    preset_key = (preset or "balanced").strip().lower().replace(" ", "_")
    base_dpi, base_quality, label = COMPRESSION_PRESETS.get(
        preset_key, COMPRESSION_PRESETS["balanced"]
    )
    target_dpi = max(48, min(300, int(dpi))) if dpi is not None else base_dpi
    target_quality = max(15, min(95, int(quality))) if quality is not None else base_quality

    size_before = input_pdf.stat().st_size
    candidates: list[tuple[int, Path, str]] = []

    gs_bin = shutil.which("gs")
    gs_out = output_pdf.with_suffix(".gs.pdf")
    if gs_bin:
        cmd = [
            gs_bin,
            "-sDEVICE=pdfwrite",
            "-dCompatibilityLevel=1.4",
            "-dNOPAUSE",
            "-dQUIET",
            "-dBATCH",
            "-dDetectDuplicateImages=true",
            "-dCompressFonts=true",
            "-dSubsetFonts=true",
            "-dDownsampleColorImages=true",
            "-dDownsampleGrayImages=true",
            "-dDownsampleMonoImages=true",
            "-dColorImageDownsampleType=/Bicubic",
            "-dGrayImageDownsampleType=/Bicubic",
            f"-dColorImageResolution={target_dpi}",
            f"-dGrayImageResolution={target_dpi}",
            f"-dMonoImageResolution={target_dpi}",
            "-dAutoFilterColorImages=false",
            "-dColorImageFilter=/DCTEncode",
            "-dAutoFilterGrayImages=false",
            "-dGrayImageFilter=/DCTEncode",
            f"-dJPEGQ={target_quality}",
            f"-sOutputFile={gs_out}",
            str(input_pdf),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if res.returncode == 0 and gs_out.exists() and gs_out.stat().st_size > 0:
            candidates.append((gs_out.stat().st_size, gs_out, "ghostscript"))

    fitz_out = output_pdf.with_suffix(".fitz.pdf")
    try:
        doc = fitz.open(input_pdf)
        try:
            doc.save(fitz_out, garbage=4, deflate=True, clean=True)
        finally:
            doc.close()
        if fitz_out.exists() and fitz_out.stat().st_size > 0:
            candidates.append((fitz_out.stat().st_size, fitz_out, "pymupdf_deflate"))
    except Exception:
        pass

    raster_out = output_pdf.with_suffix(".raster.pdf")
    best_size = min((c[0] for c in candidates), default=size_before)
    if rasterize or (preset_key in ("extreme", "high", "max") and best_size > size_before * 0.92):
        try:
            src_doc = fitz.open(input_pdf)
            out_doc = fitz.open()
            try:
                for page in src_doc:
                    pix = page.get_pixmap(dpi=target_dpi, alpha=False)
                    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                    buf = io.BytesIO()
                    img.save(buf, format="JPEG", quality=target_quality, optimize=True)
                    new_page = out_doc.new_page(width=page.rect.width, height=page.rect.height)
                    new_page.insert_image(new_page.rect, stream=buf.getvalue())
                out_doc.save(raster_out, garbage=4, deflate=True)
            finally:
                out_doc.close()
                src_doc.close()
            if raster_out.exists() and raster_out.stat().st_size > 0:
                if rasterize or raster_out.stat().st_size < best_size:
                    candidates.append((raster_out.stat().st_size, raster_out, "raster_jpeg"))
        except Exception:
            pass

    chosen_method = "original"
    if candidates:
        candidates.sort(key=lambda c: c[0])
        smallest_size, smallest_path, smallest_method = candidates[0]
        if smallest_size < size_before or rasterize:
            shutil.copy2(smallest_path, output_pdf)
            chosen_method = smallest_method
        else:
            shutil.copy2(input_pdf, output_pdf)
    else:
        shutil.copy2(input_pdf, output_pdf)

    for _, p, _ in candidates:
        p.unlink(missing_ok=True)
    gs_out.unlink(missing_ok=True)
    fitz_out.unlink(missing_ok=True)
    raster_out.unlink(missing_ok=True)

    size_after = output_pdf.stat().st_size
    saved_bytes = max(0, size_before - size_after)
    saved_pct = round((saved_bytes / size_before) * 100, 1) if size_before else 0.0

    return {
        "preset": preset_key,
        "label": label,
        "dpi": target_dpi,
        "quality": target_quality,
        "method": chosen_method,
        "size_before": size_before,
        "size_after": size_after,
        "saved_bytes": saved_bytes,
        "saved_pct": saved_pct,
    }


def repair_pdf(input_pdf: Path, output_pdf: Path) -> dict[str, Any]:
    method = "pikepdf"
    try:
        with pikepdf.open(input_pdf) as pdf:
            pdf.save(output_pdf, linearize=True)
    except Exception:
        gs_bin = shutil.which("gs")
        if gs_bin:
            res = subprocess.run(
                [
                    gs_bin,
                    "-o",
                    str(output_pdf),
                    "-sDEVICE=pdfwrite",
                    "-dPDFSETTINGS=/prepress",
                    str(input_pdf),
                ],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if res.returncode == 0 and output_pdf.exists():
                method = "ghostscript"
            else:
                doc = fitz.open(input_pdf)
                doc.save(output_pdf, garbage=4, deflate=True, clean=True)
                doc.close()
                method = "pymupdf"
        else:
            doc = fitz.open(input_pdf)
            doc.save(output_pdf, garbage=4, deflate=True, clean=True)
            doc.close()
            method = "pymupdf"

    with fitz.open(output_pdf) as d:
        pages = len(d)
    return {
        "method": method,
        "pages": pages,
        "size_before": input_pdf.stat().st_size,
        "size_after": output_pdf.stat().st_size,
    }


_OCR_ENGINE = None


def _get_ocr_engine():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def ocr_pdf(
    input_pdf: Path,
    output_pdf: Path,
    force: bool = False,
    dpi: int = 200,
    password: str | None = None,
) -> dict[str, Any]:
    engine = _get_ocr_engine()
    doc = open_pdf_with_password(input_pdf, password)
    ocred_pages = 0
    total_words = 0
    try:
        for page in doc:
            existing_text = (page.get_text("text") or "").strip()
            if existing_text and not force:
                continue

            pix = page.get_pixmap(dpi=dpi, alpha=False)
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
            result, _ = engine(img)
            if not result:
                continue

            sx = page.rect.width / max(pix.width, 1)
            sy = page.rect.height / max(pix.height, 1)
            ocred_pages += 1

            for item in result:
                box, text, _conf = item
                if not text:
                    continue
                xs = [pt[0] * sx for pt in box]
                ys = [pt[1] * sy for pt in box]
                x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
                fontsize = max(6.0, (y1 - y0) * 0.85)
                # render_mode=3 embeds invisible searchable text aligned over scanned image
                page.insert_text(
                    fitz.Point(x0, y1 - fontsize * 0.15),
                    text,
                    fontsize=fontsize,
                    render_mode=3,
                )
                total_words += len(text.split())

        doc.save(output_pdf, garbage=4, deflate=True)
        return {
            "pages": len(doc),
            "ocred_pages": ocred_pages,
            "words_recognized": total_words,
            "size_before": input_pdf.stat().st_size,
            "size_after": output_pdf.stat().st_size,
        }
    finally:
        doc.close()


def flatten_pdf(
    input_pdf: Path,
    output_pdf: Path,
    password: str | None = None,
) -> dict[str, Any]:
    doc = open_pdf_with_password(input_pdf, password)
    try:
        annot_count = sum(len(list(p.annots() or [])) + len(list(p.widgets() or [])) for p in doc)
        doc.bake(annots=True, widgets=True)
        doc.save(output_pdf, garbage=4, deflate=True)
        return {
            "pages": len(doc),
            "flattened_items": annot_count,
            "size_before": input_pdf.stat().st_size,
            "size_after": output_pdf.stat().st_size,
        }
    finally:
        doc.close()


def remove_blank_pages(
    input_pdf: Path,
    output_pdf: Path,
    threshold: float = 0.995,
    password: str | None = None,
) -> dict[str, Any]:
    doc = open_pdf_with_password(input_pdf, password)
    try:
        total = len(doc)
        blank_pages: list[int] = []
        keep_indices: list[int] = []
        for idx in range(total):
            page = doc[idx]
            text = (page.get_text("text") or "").strip()
            if text:
                keep_indices.append(idx)
                continue
            pix = page.get_pixmap(dpi=72, colorspace=fitz.csGRAY, alpha=False)
            arr = np.frombuffer(pix.samples, dtype=np.uint8)
            white_ratio = float(np.mean(arr >= 248)) if arr.size else 1.0
            if white_ratio >= threshold:
                blank_pages.append(idx + 1)
            else:
                keep_indices.append(idx)

        if not keep_indices:
            # Never leave a 0-page PDF
            keep_indices = [0]
            blank_pages = [p for p in blank_pages if p != 1]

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
            "removed_pages": blank_pages,
            "size_before": input_pdf.stat().st_size,
            "size_after": output_pdf.stat().st_size,
        }
    finally:
        doc.close()


def pdf_to_grayscale(
    input_pdf: Path,
    output_pdf: Path,
    dpi: int = 150,
    password: str | None = None,
) -> dict[str, Any]:
    gs_bin = shutil.which("gs")
    method = "ghostscript"
    if gs_bin and not password:
        res = subprocess.run(
            [
                gs_bin,
                "-sDEVICE=pdfwrite",
                "-dNOPAUSE",
                "-dQUIET",
                "-dBATCH",
                "-sColorConversionStrategy=Gray",
                "-dProcessColorModel=/DeviceGray",
                "-dCompatibilityLevel=1.4",
                f"-sOutputFile={output_pdf}",
                str(input_pdf),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if res.returncode != 0 or not output_pdf.exists():
            gs_bin = None

    if not gs_bin or password:
        method = "pymupdf_gray"
        src = open_pdf_with_password(input_pdf, password)
        out = fitz.open()
        try:
            for page in src:
                pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY, alpha=False)
                img = Image.frombytes("L", [pix.width, pix.height], pix.samples)
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                np_page = out.new_page(width=page.rect.width, height=page.rect.height)
                np_page.insert_image(np_page.rect, stream=buf.getvalue())
            out.save(output_pdf, garbage=4, deflate=True)
        finally:
            out.close()
            src.close()

    with fitz.open(output_pdf) as d:
        pages = len(d)
    return {
        "method": method,
        "pages": pages,
        "size_before": input_pdf.stat().st_size,
        "size_after": output_pdf.stat().st_size,
    }
