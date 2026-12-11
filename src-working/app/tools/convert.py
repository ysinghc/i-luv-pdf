from __future__ import annotations

import html
import io
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import img2pdf
import openpyxl
import pymupdf as fitz
import pymupdf4llm
from PIL import Image, ImageEnhance, ImageFilter, ImageOps
from pptx import Presentation
from pptx.util import Inches

from app.tools.common import open_pdf_with_password, parse_page_spec

PAGE_SIZES_PT: dict[str, tuple[float, float]] = {
    "a4": (595.28, 841.89),
    "letter": (612.0, 792.0),
}


def pdf_to_images(
    input_pdf: Path,
    out_dir: Path,
    fmt: str = "png",
    pages: Any = "all",
    dpi: int = 150,
    quality: int = 88,
    prefix: str = "page",
    password: str | None = None,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    norm_fmt = (fmt or "png").strip().lower()
    if norm_fmt == "jpg":
        norm_fmt = "jpeg"
    if norm_fmt not in ("png", "jpeg"):
        raise ValueError(f"Unsupported image format {fmt!r}; expected 'png' or 'jpeg'.")

    target_dpi = max(72, min(300, int(dpi or 150)))
    target_quality = max(10, min(100, int(quality or 88)))

    doc = open_pdf_with_password(input_pdf, password)
    images: list[dict[str, Any]] = []
    try:
        total = len(doc)
        selected = parse_page_spec(pages, total)
        ext = "jpg" if norm_fmt == "jpeg" else "png"
        mime = "image/jpeg" if norm_fmt == "jpeg" else "image/png"

        for p_num in selected:
            page = doc[p_num - 1]
            pix = page.get_pixmap(dpi=target_dpi, alpha=False)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            filename = f"{prefix}_{p_num:03d}.{ext}"
            out_path = out_dir / filename
            if norm_fmt == "jpeg":
                img.save(out_path, format="JPEG", quality=target_quality, optimize=True)
            else:
                img.save(out_path, format="PNG", optimize=True)
            images.append(
                {
                    "filename": filename,
                    "path": out_path,
                    "mime_type": mime,
                    "size_bytes": out_path.stat().st_size,
                    "width": pix.width,
                    "height": pix.height,
                    "page_number": p_num,
                }
            )

        zip_name = f"{prefix}_images_{norm_fmt}.zip"
        zip_path = out_dir / zip_name
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in images:
                zf.write(item["path"], arcname=item["filename"])

        return {
            "format": norm_fmt,
            "dpi": target_dpi,
            "quality": target_quality,
            "pages": selected,
            "images": images,
            "zip_filename": zip_name,
            "zip_path": zip_path,
            "zip_size_bytes": zip_path.stat().st_size,
        }
    finally:
        doc.close()


def _prepare_rgb_image(path: Path) -> Image.Image:
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", img.size, (255, 255, 255))
        if img.mode == "P":
            img = img.convert("RGBA")
        bg.paste(img, mask=img.split()[-1] if "A" in img.mode else None)
        return bg
    if img.mode != "RGB":
        return img.convert("RGB")
    return img


def images_to_pdf(
    image_paths: list[Path],
    output_pdf: Path,
    page_size: str = "fit",
    orientation: str = "auto",
    margin_mm: float = 0.0,
) -> dict[str, Any]:
    if not image_paths:
        raise ValueError("No images available to convert into a PDF.")

    size_key = (page_size or "fit").strip().lower()
    orient = (orientation or "auto").strip().lower()
    margin_pt = max(0.0, float(margin_mm or 0.0)) * 2.83464567

    if size_key == "fit" and margin_pt == 0.0:
        buffers: list[bytes] = []
        for path in image_paths:
            rgb = _prepare_rgb_image(path)
            buf = io.BytesIO()
            if path.suffix.lower() in (".jpg", ".jpeg"):
                rgb.save(buf, format="JPEG", quality=92, optimize=True)
            else:
                rgb.save(buf, format="PNG")
            buffers.append(buf.getvalue())
        output_pdf.write_bytes(img2pdf.convert(buffers))
    else:
        out_doc = fitz.open()
        try:
            for path in image_paths:
                rgb = _prepare_rgb_image(path)
                w_px, h_px = rgb.size
                if size_key in PAGE_SIZES_PT:
                    pw, ph = PAGE_SIZES_PT[size_key]
                    if orient == "landscape" or (orient == "auto" and w_px > h_px):
                        pw, ph = max(pw, ph), min(pw, ph)
                    elif orient == "portrait":
                        pw, ph = min(pw, ph), max(pw, ph)
                else:
                    pw, ph = float(w_px) * 0.75, float(h_px) * 0.75

                page = out_doc.new_page(width=pw, height=ph)
                avail_w = max(10.0, pw - 2 * margin_pt)
                avail_h = max(10.0, ph - 2 * margin_pt)
                scale = min(avail_w / max(w_px, 1), avail_h / max(h_px, 1))
                draw_w = w_px * scale
                draw_h = h_px * scale
                rect = fitz.Rect(
                    (pw - draw_w) / 2.0,
                    (ph - draw_h) / 2.0,
                    (pw + draw_w) / 2.0,
                    (ph + draw_h) / 2.0,
                )
                buf = io.BytesIO()
                rgb.save(buf, format="JPEG", quality=92, optimize=True)
                page.insert_image(rect, stream=buf.getvalue())
            out_doc.save(output_pdf, garbage=4, deflate=True)
        finally:
            out_doc.close()

    with fitz.open(output_pdf) as d:
        page_count = len(d)
    return {
        "image_count": len(image_paths),
        "page_count": page_count,
        "page_size": page_size,
        "orientation": orient,
        "size_after": output_pdf.stat().st_size,
    }


def scan_to_pdf(
    image_paths: list[Path],
    output_pdf: Path,
    page_size: str = "A4",
    contrast: float = 1.35,
    grayscale: bool = True,
) -> dict[str, Any]:
    if not image_paths:
        raise ValueError("Upload scanned image(s) first.")
    with tempfile.TemporaryDirectory() as tmp:
        enhanced_paths: list[Path] = []
        for idx, src in enumerate(image_paths, 1):
            img = _prepare_rgb_image(src)
            if grayscale:
                img = ImageOps.grayscale(img).convert("RGB")
            img = ImageOps.autocontrast(img, cutoff=1)
            img = ImageEnhance.Contrast(img).enhance(float(contrast or 1.35))
            img = img.filter(ImageFilter.SHARPEN)
            out_p = Path(tmp) / f"scan_{idx:03d}.jpg"
            img.save(out_p, format="JPEG", quality=90, optimize=True)
            enhanced_paths.append(out_p)
        res = images_to_pdf(enhanced_paths, output_pdf, page_size=page_size, margin_mm=6.0)
        res["scanned_images"] = len(enhanced_paths)
        return res


def pdf_to_word(
    input_pdf: Path,
    output_docx: Path,
    password: str | None = None,
) -> dict[str, Any]:
    src = input_pdf
    tmp_dec = None
    if password:
        tmp_dec = output_docx.with_suffix(".dec.pdf")
        d = open_pdf_with_password(input_pdf, password)
        d.save(tmp_dec)
        d.close()
        src = tmp_dec

    method = "pdf2docx"
    try:
        from pdf2docx import Converter

        cv = Converter(str(src))
        try:
            cv.convert(str(output_docx))
        finally:
            cv.close()
    except Exception:
        method = "python_docx_fallback"
        from docx import Document

        doc_out = Document()
        pdf = open_pdf_with_password(src, password)
        try:
            for idx, page in enumerate(pdf, 1):
                if idx > 1:
                    doc_out.add_page_break()
                text = page.get_text("text") or ""
                for para in text.splitlines():
                    if para.strip():
                        doc_out.add_paragraph(para.strip())
            doc_out.save(str(output_docx))
        finally:
            pdf.close()
    finally:
        if tmp_dec:
            tmp_dec.unlink(missing_ok=True)

    return {"method": method, "size_bytes": output_docx.stat().st_size}


def pdf_to_excel(
    input_pdf: Path,
    output_xlsx: Path,
    password: str | None = None,
) -> dict[str, Any]:
    wb = openpyxl.Workbook()
    ws_default = wb.active
    doc = open_pdf_with_password(input_pdf, password)
    tables_found = 0
    try:
        for p_idx, page in enumerate(doc, 1):
            finder = page.find_tables()
            tables = finder.tables if finder else []
            if tables:
                for t_idx, tbl in enumerate(tables, 1):
                    tables_found += 1
                    ws = ws_default if tables_found == 1 else wb.create_sheet()
                    ws.title = f"P{p_idx}_T{t_idx}"[:31]
                    for row in tbl.extract():
                        ws.append([cell if cell is not None else "" for cell in row])
            else:
                # Fallback: store lines of page text in a sheet if no structured tables
                lines = [ln.strip() for ln in (page.get_text("text") or "").splitlines() if ln.strip()]
                if lines:
                    ws = wb.create_sheet(title=f"Page_{p_idx}"[:31])
                    for ln in lines:
                        ws.append([ln])

        if tables_found == 0 and len(wb.sheetnames) > 1:
            wb.remove(ws_default)
        elif tables_found == 0 and ws_default.max_row == 1 and ws_default["A1"].value is None:
            ws_default.title = "Extracted_Text"
            ws_default.append(["No structured tables or text found in PDF."])

        wb.save(output_xlsx)
        return {
            "tables_found": tables_found,
            "sheets": len(wb.sheetnames),
            "size_bytes": output_xlsx.stat().st_size,
        }
    finally:
        doc.close()


def pdf_to_powerpoint(
    input_pdf: Path,
    output_pptx: Path,
    dpi: int = 160,
    password: str | None = None,
) -> dict[str, Any]:
    doc = open_pdf_with_password(input_pdf, password)
    prs = Presentation()
    blank_layout = prs.slide_layouts[6]
    try:
        if len(doc) > 0:
            rect = doc[0].rect
            prs.slide_width = Inches(min(13.333, max(6.0, rect.width / 72.0)))
            prs.slide_height = Inches(min(10.0, max(4.5, rect.height / 72.0)))

        for page in doc:
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            buf = io.BytesIO()
            Image.frombytes("RGB", [pix.width, pix.height], pix.samples).save(
                buf, format="PNG", optimize=True
            )
            buf.seek(0)
            slide = prs.slides.add_slide(blank_layout)
            slide.shapes.add_picture(
                buf, Inches(0), Inches(0), width=prs.slide_width, height=prs.slide_height
            )
            text = (page.get_text("text") or "").strip()
            if text:
                slide.notes_slide.notes_text_frame.text = text[:4000]

        prs.save(str(output_pptx))
        return {"slides": len(doc), "size_bytes": output_pptx.stat().st_size}
    finally:
        doc.close()


def pdf_to_html(
    input_pdf: Path,
    output_html: Path,
    password: str | None = None,
) -> dict[str, Any]:
    doc = open_pdf_with_password(input_pdf, password)
    try:
        sections: list[str] = []
        for idx, page in enumerate(doc, 1):
            body = page.get_text("html") or ""
            sections.append(
                f'<section class="pdf-page" data-page="{idx}">'
                f'<h2 style="font-family:sans-serif;color:#555;font-size:12px;">Page {idx}</h2>'
                f"{body}</section>"
            )
        doc_html = (
            "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
            f"<title>{html.escape(input_pdf.stem)}</title>"
            "<style>body{background:#f5f6f8;margin:2rem auto;max-width:900px;font-family:sans-serif;}"
            ".pdf-page{background:#fff;padding:1.5rem;margin-bottom:1.5rem;border:1px solid #ddd;border-radius:8px;overflow:auto;}</style>"
            "</head><body>" + "\n".join(sections) + "</body></html>"
        )
        output_html.write_text(doc_html, encoding="utf-8")
        return {"pages": len(doc), "size_bytes": output_html.stat().st_size}
    finally:
        doc.close()


def pdf_to_text(
    input_pdf: Path,
    output_txt: Path,
    password: str | None = None,
) -> dict[str, Any]:
    doc = open_pdf_with_password(input_pdf, password)
    try:
        chunks = []
        for idx, page in enumerate(doc, 1):
            chunks.append(f"=== Page {idx} ===\n{(page.get_text('text') or '').strip()}")
        content = "\n\n".join(chunks).strip() + "\n"
        output_txt.write_text(content, encoding="utf-8")
        return {
            "pages": len(doc),
            "chars": len(content),
            "size_bytes": output_txt.stat().st_size,
        }
    finally:
        doc.close()


def pdf_to_markdown(
    input_pdf: Path,
    output_md: Path,
    password: str | None = None,
) -> dict[str, Any]:
    src = input_pdf
    tmp_dec = None
    if password:
        tmp_dec = output_md.with_suffix(".dec.pdf")
        d = open_pdf_with_password(input_pdf, password)
        d.save(tmp_dec)
        d.close()
        src = tmp_dec
    try:
        md_text = pymupdf4llm.to_markdown(str(src))
        output_md.write_text(md_text, encoding="utf-8")
        return {"chars": len(md_text), "size_bytes": output_md.stat().st_size}
    finally:
        if tmp_dec:
            tmp_dec.unlink(missing_ok=True)


def pdf_to_pdfa(
    input_pdf: Path,
    output_pdf: Path,
    level: int = 2,
) -> dict[str, Any]:
    gs_bin = shutil.which("gs")
    if not gs_bin:
        raise RuntimeError("Ghostscript (gs) is required for PDF/A conversion.")
    pdfa_level = 2 if int(level or 2) not in (1, 2, 3) else int(level or 2)
    res = subprocess.run(
        [
            gs_bin,
            f"-dPDFA={pdfa_level}",
            "-dBATCH",
            "-dNOPAUSE",
            "-dQUIET",
            "-sColorConversionStrategy=RGB",
            "-sDEVICE=pdfwrite",
            "-dPDFACompatibilityPolicy=1",
            f"-sOutputFile={output_pdf}",
            str(input_pdf),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if res.returncode != 0 or not output_pdf.exists():
        raise RuntimeError(f"PDF/A conversion failed: {res.stderr[:200]}")
    with fitz.open(output_pdf) as d:
        pages = len(d)
    return {
        "pdfa_level": f"PDF/A-{pdfa_level}b",
        "pages": pages,
        "size_bytes": output_pdf.stat().st_size,
    }


def office_to_pdf(input_file: Path, output_pdf: Path) -> dict[str, Any]:
    lo_bin = shutil.which("libreoffice") or shutil.which("soffice")
    if not lo_bin:
        raise RuntimeError("LibreOffice is required for Office-to-PDF conversion.")
    with tempfile.TemporaryDirectory() as tmp:
        profile_dir = Path(tmp) / "lo_profile"
        out_dir = Path(tmp) / "out"
        out_dir.mkdir(parents=True, exist_ok=True)
        res = subprocess.run(
            [
                lo_bin,
                "--headless",
                f"-env:UserInstallation=file://{profile_dir}",
                "--convert-to",
                "pdf",
                "--outdir",
                str(out_dir),
                str(input_file),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        produced = list(out_dir.glob("*.pdf"))
        if res.returncode != 0 or not produced:
            raise RuntimeError(
                f"LibreOffice conversion failed: {res.stderr or res.stdout}"
            )
        shutil.copy2(produced[0], output_pdf)

    with fitz.open(output_pdf) as d:
        pages = len(d)
    return {
        "source": input_file.name,
        "pages": pages,
        "size_after": output_pdf.stat().st_size,
    }


def html_to_pdf(
    output_pdf: Path,
    html_file: Path | None = None,
    html_content: str | None = None,
) -> dict[str, Any]:
    if html_file and html_file.exists():
        raw = html_file.read_text(encoding="utf-8", errors="ignore")
    elif html_content:
        raw = html_content
    else:
        raise ValueError("Provide an HTML file or HTML content to convert.")

    story = fitz.Story(html=raw)
    writer = fitz.DocumentWriter(str(output_pdf))
    mediabox = fitz.paper_rect("a4")
    where = mediabox + (36, 36, -36, -36)
    more = 1
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev, None)
        writer.end_page()
    writer.close()

    with fitz.open(output_pdf) as d:
        pages = len(d)
    return {"pages": pages, "size_after": output_pdf.stat().st_size}
