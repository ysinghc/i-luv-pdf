from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

from docx import Document as DocxDocument
import openpyxl
from PIL import Image, ImageDraw
from pptx import Presentation
import pymupdf as fitz

from app.models import PlannedAction
from app.session_store import SessionManager
from app import pdf_ops


def make_rich_pdf(path: Path, num_pages: int = 3, with_blank_last: bool = False) -> None:
    doc = fitz.open()
    for i in range(1, num_pages + 1):
        p = doc.new_page(width=595, height=842)
        if with_blank_last and i == num_pages:
            continue
        p.insert_text((72, 80), f"Draft Report Page {i}", fontsize=20)
        p.insert_text((72, 120), f"Contact: user{i}@example.com before deadline.", fontsize=12)
        # Add a tiny table grid so pdf_to_excel finds a table
        shape = p.new_shape()
        shape.draw_rect(fitz.Rect(72, 160, 400, 220))
        shape.draw_line(fitz.Point(230, 160), fitz.Point(230, 220))
        shape.draw_line(fitz.Point(72, 190), fitz.Point(400, 190))
        shape.finish(color=(0, 0, 0), width=1)
        shape.commit()
        p.insert_text((82, 180), "Item", fontsize=10)
        p.insert_text((240, 180), "Value", fontsize=10)
        p.insert_text((82, 210), f"Row {i}", fontsize=10)
        p.insert_text((240, 210), f"{i * 100}", fontsize=10)
    doc.save(path)
    doc.close()


class AllToolsIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.manager = SessionManager(root=self.root / "sessions")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_organize_and_optimize_tools(self) -> None:
        sid = self.manager.create_session().session_id
        p1 = self.root / "main.pdf"
        p2 = self.root / "extra.pdf"
        make_rich_pdf(p1, num_pages=4, with_blank_last=True)
        make_rich_pdf(p2, num_pages=2)

        self.manager.upload_pdf(sid, "main.pdf", p1.read_bytes())
        self.manager.upload_extra_files(sid, [("extra.pdf", p2.read_bytes())])

        plan = [
            PlannedAction(action_id="o1", tool="remove_blank_pages", params={}, summary="Remove blank"),
            PlannedAction(action_id="o2", tool="rotate_pdf", params={"angle": 90, "pages": "1"}, summary="Rotate p1"),
            PlannedAction(action_id="o3", tool="reverse_pages", params={}, summary="Reverse"),
            PlannedAction(action_id="o4", tool="duplicate_pages", params={"pages": [1], "copies": 1}, summary="Duplicate"),
            PlannedAction(action_id="o5", tool="add_pages", params={"pages": "1", "insert_at": 2}, summary="Add page"),
            PlannedAction(action_id="o6", tool="pdf_to_grayscale", params={"dpi": 100}, summary="Grayscale"),
            PlannedAction(action_id="o7", tool="flatten_pdf", params={}, summary="Flatten"),
            PlannedAction(action_id="o8", tool="repair_pdf", params={}, summary="Repair"),
            PlannedAction(action_id="o9", tool="split_pdf", params={"mode": "every_n", "every_n": 2}, summary="Split"),
        ]
        state = self.manager.append_and_execute_plan(sid, plan, prompt="organize & optimize")
        assert state.document is not None
        self.assertEqual(state.document.page_count, 5)
        self.assertTrue(any(f.filename.endswith(".pdf") for f in state.generated_files))
        self.assertEqual(len(state.generated_zips), 1)

        # Merge PDFs
        st2 = self.manager.append_and_execute_plan(
            sid, [PlannedAction(action_id="m1", tool="merge_pdfs", params={}, summary="Merge")]
        )
        assert st2.document is not None
        self.assertEqual(st2.document.page_count, 7)

        # Revert ONLY merge_pdfs -> back to 5 pages
        st3 = self.manager.toggle_operation(sid, st2.audit_trail[-1].op_id, "revert")
        assert st3.document is not None
        self.assertEqual(st3.document.page_count, 5)

    def test_ocr_on_scanned_image_pdf(self) -> None:
        # Render text as pure image PDF with zero embedded text, then run ocr_pdf
        img = Image.new("RGB", (800, 300), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.text((40, 100), "INVOICE TOTAL 4200 USD", fill=(0, 0, 0))
        img_path = self.root / "scan.png"
        img.save(img_path)

        scan_pdf = self.root / "scan.pdf"
        pdf_ops.scan_to_pdf([img_path], scan_pdf, page_size="A4")
        ocr_out = self.root / "ocr.pdf"
        res = pdf_ops.ocr_pdf(scan_pdf, ocr_out, force=True, dpi=200)
        self.assertEqual(res["ocred_pages"], 1)

    def test_convert_from_and_to_pdf(self) -> None:
        sid = self.manager.create_session().session_id
        p1 = self.root / "conv.pdf"
        make_rich_pdf(p1, num_pages=2)
        self.manager.upload_pdf(sid, "conv.pdf", p1.read_bytes())

        exports = [
            PlannedAction(action_id="c1", tool="pdf_to_word", params={}, summary="Word"),
            PlannedAction(action_id="c2", tool="pdf_to_excel", params={}, summary="Excel"),
            PlannedAction(action_id="c3", tool="pdf_to_powerpoint", params={"dpi": 96}, summary="PPT"),
            PlannedAction(action_id="c4", tool="pdf_to_html", params={}, summary="HTML"),
            PlannedAction(action_id="c5", tool="pdf_to_text", params={}, summary="TXT"),
            PlannedAction(action_id="c6", tool="pdf_to_markdown", params={}, summary="MD"),
            PlannedAction(action_id="c7", tool="pdf_to_jpg", params={"pages": "1", "dpi": 96}, summary="JPG"),
            PlannedAction(action_id="c8", tool="pdf_to_png", params={"pages": "2", "dpi": 96}, summary="PNG"),
            PlannedAction(action_id="c9", tool="pdf_to_pdfa", params={"level": 2}, summary="PDF/A"),
        ]
        state = self.manager.append_and_execute_plan(sid, exports)
        exts = {Path(f.filename).suffix.lower() for f in state.generated_files}
        self.assertEqual(exts, {".docx", ".xlsx", ".pptx", ".html", ".txt", ".md"})
        self.assertEqual(len(state.generated_images), 2)

        # Office & HTML -> PDF
        docx_p = self.root / "sample.docx"
        d = DocxDocument()
        d.add_paragraph("Hello from Word")
        d.save(docx_p)

        xlsx_p = self.root / "sample.xlsx"
        wb = openpyxl.Workbook()
        wb.active.append(["A", "B"])
        wb.save(xlsx_p)

        pptx_p = self.root / "sample.pptx"
        prs = Presentation()
        prs.slides.add_slide(prs.slide_layouts[6])
        prs.save(pptx_p)

        html_p = self.root / "sample.html"
        html_p.write_text("<html><body><h1>Hello HTML</h1></body></html>", encoding="utf-8")

        self.manager.upload_extra_files(
            sid,
            [
                ("sample.docx", docx_p.read_bytes()),
                ("sample.xlsx", xlsx_p.read_bytes()),
                ("sample.pptx", pptx_p.read_bytes()),
                ("sample.html", html_p.read_bytes()),
            ],
        )
        to_pdf_plan = [
            PlannedAction(action_id="t1", tool="word_to_pdf", params={}, summary="Word->PDF"),
            PlannedAction(action_id="t2", tool="excel_to_pdf", params={}, summary="Excel->PDF"),
            PlannedAction(action_id="t3", tool="powerpoint_to_pdf", params={}, summary="PPT->PDF"),
            PlannedAction(action_id="t4", tool="html_to_pdf", params={}, summary="HTML->PDF"),
        ]
        st2 = self.manager.append_and_execute_plan(sid, to_pdf_plan)
        self.assertTrue(all(op.status == "active" for op in st2.audit_trail))
        assert st2.document is not None
        self.assertGreaterEqual(st2.document.page_count, 1)

    def test_edit_and_security_tools(self) -> None:
        sid = self.manager.create_session().session_id
        p1 = self.root / "sec.pdf"
        make_rich_pdf(p1, num_pages=2)
        self.manager.upload_pdf(sid, "sec.pdf", p1.read_bytes())

        edit_sec_plan = [
            PlannedAction(action_id="e1", tool="edit_pdf", params={"find_text": "Draft", "replace_text": "Final"}, summary="Edit"),
            PlannedAction(action_id="e2", tool="add_page_numbers", params={"position": "bottom-right"}, summary="Page nums"),
            PlannedAction(action_id="e3", tool="add_watermark", params={"text": "CONFIDENTIAL"}, summary="Watermark"),
            PlannedAction(action_id="e4", tool="crop_pdf", params={"margin_mm": 10}, summary="Crop"),
            PlannedAction(action_id="e5", tool="add_header_footer", params={"footer": "Internal"}, summary="Header/Footer"),
            PlannedAction(action_id="e6", tool="stamp_pdf", params={"label": "APPROVED", "color": "green"}, summary="Stamp"),
            PlannedAction(action_id="e7", tool="highlight_pdf", params={"text": "deadline"}, summary="Highlight"),
            PlannedAction(action_id="e8", tool="redact_pdf", params={"patterns": ["email"]}, summary="Redact"),
            PlannedAction(action_id="e9", tool="sign_pdf", params={"signer_name": "Jane Doe"}, summary="Visual sign"),
            PlannedAction(action_id="s1", tool="metadata_editor", params={"author": "QA", "title": "Final"}, summary="Meta"),
            PlannedAction(action_id="s2", tool="digital_sign_pdf", params={"signer_name": "Jane Doe"}, summary="Digital sign"),
            PlannedAction(action_id="s3", tool="protect_pdf", params={"user_password": "pw123"}, summary="Protect"),
            PlannedAction(action_id="s4", tool="security_check", params={}, summary="Security check"),
        ]
        state = self.manager.append_and_execute_plan(sid, edit_sec_plan)
        self.assertTrue(
            all(op.status == "active" for op in state.audit_trail),
            [(op.tool, op.status, op.status_reason) for op in state.audit_trail],
        )
        rep_file = [f for f in state.generated_files if f.kind == "report"]
        self.assertEqual(len(rep_file), 1)
        rel = rep_file[0].url.split("/files/", 1)[1].split("?", 1)[0]
        rep_json = json.loads(self.manager.get_file_path(sid, rel).read_text())
        self.assertTrue(rep_json["encrypted"])

        # Now unlock and verify security_check shows encrypted=False
        st_unlock = self.manager.append_and_execute_plan(
            sid,
            [
                PlannedAction(action_id="u1", tool="unlock_pdf", params={"password": "pw123"}, summary="Unlock"),
                PlannedAction(action_id="u2", tool="security_check", params={}, summary="Security check 2"),
            ],
        )
        rep2 = [f for f in st_unlock.generated_files if f.kind == "report"][-1]
        rel2 = rep2.url.split("/files/", 1)[1].split("?", 1)[0]
        rep2_json = json.loads(self.manager.get_file_path(sid, rel2).read_text())
        self.assertFalse(rep2_json["encrypted"])


if __name__ == "__main__":
    unittest.main()
