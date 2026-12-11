from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pymupdf as fitz

from app import pdf_ops
from app.llm_agent import (
    _canonicalize_raw_actions,
    _exec_read_page,
    _exec_search_pdf,
    _exec_search_tools,
    _extract_json_actions,
    _normalize_actions,
    _reflexion_validate,
)
from app.models import DocumentInfo, PagePreview, PlannedAction, SessionState
from app.session_store import SessionManager
from app.tool_registry import order_actions_by_dependencies


class MultiStepPlannerTests(unittest.TestCase):
    def test_odd_even_first_last_page_specs(self) -> None:
        self.assertEqual(pdf_ops.parse_page_spec("odd", 7), [1, 3, 5, 7])
        self.assertEqual(pdf_ops.parse_page_spec("odd numbered pages", 7), [1, 3, 5, 7])
        self.assertEqual(pdf_ops.parse_page_spec("even", 7), [2, 4, 6])
        self.assertEqual(pdf_ops.parse_page_spec("first 3", 7), [1, 2, 3])
        self.assertEqual(pdf_ops.parse_page_spec("last 2 pages", 7), [6, 7])

    def test_react_inspect_tools_search_read_and_search_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "date_and_annex.pdf"
            doc = fitz.open()
            p1 = doc.new_page()
            p1.insert_text((446, 56), "Date: 07/12/2026", fontsize=11)
            p1.insert_text((72, 120), "See Annexure A attached on page 2.", fontsize=11)
            p2 = doc.new_page()
            p2.insert_text((72, 72), 'Annexure "A"\nForm for student certificate', fontsize=11)
            doc.save(p)
            doc.close()

            s_date = _exec_search_pdf(p, None, "Date")
            self.assertIn("p1:", s_date)
            self.assertIn("Date: 07/12/2026", s_date)

            s_annex = _exec_search_pdf(p, None, "Annexure A")
            self.assertIn("p2:", s_annex)

            page1_text = _exec_read_page(p, None, 1)
            self.assertIn("Date: 07/12/2026", page1_text)

            page_clamped = _exec_read_page(p, None, 99)
            self.assertIn("Page 2/2:", page_clamped)
            self.assertIn("Annexure", page_clamped)

            state = SessionState(
                session_id="s-tools",
                document=DocumentInfo(
                    filename="date_and_annex.pdf",
                    page_count=2,
                    size_bytes=2000,
                    original_filename="date_and_annex.pdf",
                    original_page_count=2,
                    original_size_bytes=2000,
                    pages=[PagePreview(page_number=i, width_pt=595, height_pt=842, thumbnail_url="") for i in (1, 2)],
                ),
            )
            desc, names = _exec_search_tools("password protect encrypt pdf", state)
            self.assertIn("protect_pdf", names)
            self.assertIn("protect_pdf", desc)

    def test_reflexion_validation_and_date_edit(self) -> None:
        raw_action_key = '{"action": "pdf_to_word", "params": {}}'
        extracted = _extract_json_actions(raw_action_key)
        self.assertEqual(len(extracted), 1)
        canon = _canonicalize_raw_actions(extracted)
        self.assertEqual(canon[0]["tool"], "pdf_to_word")

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "date_doc.pdf"
            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((446, 56), "Date: 07/12/2026", fontsize=11)
            page.insert_text((72, 120), "Date of initial admission: 14 August 2024", fontsize=11)
            doc.save(p)
            doc.close()

            state = SessionState(
                session_id="s-ref",
                document=DocumentInfo(
                    filename="date_doc.pdf",
                    page_count=1,
                    size_bytes=p.stat().st_size,
                    original_filename="date_doc.pdf",
                    original_page_count=1,
                    original_size_bytes=p.stat().st_size,
                    pages=[PagePreview(page_number=1, width_pt=595, height_pt=842, thumbnail_url="")],
                ),
            )

            # Reflexion must catch nonexistent find_text and prompt inspection
            err_missing = _reflexion_validate(
                [{"tool": "edit_pdf", "params": {"find_text": "11/12/2026", "replace_text": "11 December 2026"}}],
                state,
                p,
                None,
            )
            self.assertIsNotNone(err_missing)
            self.assertIn("read_page", err_missing or "")

            # Reflexion passes when exact text exists in PDF
            ok_edit = _reflexion_validate(
                [{"tool": "edit_pdf", "params": {"find_text": "07/12/2026", "replace_text": "11 December 2026"}}],
                state,
                p,
                None,
            )
            self.assertIsNone(ok_edit)

            # Reflexion catches deleting all pages
            err_all_del = _reflexion_validate(
                [{"tool": "remove_pages", "params": {"pages": [1]}}],
                state,
                p,
                None,
            )
            self.assertIsNotNone(err_all_del)

            # Also verify edit_pdf cleanly replaces 07/12/2026 with 11 December 2026 without clipping
            out = Path(tmp) / "date_out.pdf"
            res = pdf_ops.edit_pdf(p, out, find_text="07/12/2026", replace_text="11 December 2026")
            self.assertEqual(res["edits"], 1)
            with fitz.open(out) as d2:
                self.assertIn("11 December 2026", d2[0].get_text("text"))

    def test_dag_dependency_ordering(self) -> None:
        raw = [
            {"tool": "protect_pdf", "params": {"user_password": "29092005"}},
            {"tool": "extract_pages", "params": {"pages": "odd"}},
        ]
        ordered = order_actions_by_dependencies(_canonicalize_raw_actions(raw))
        self.assertEqual([a["tool"] for a in ordered], ["extract_pages", "protect_pdf"])

        # Complex 5-tool backwards order
        raw5 = [
            {"tool": "protect_pdf", "params": {"user_password": "new"}},
            {"tool": "compress_pdf", "params": {"preset": "balanced"}},
            {"tool": "add_page_numbers", "params": {}},
            {"tool": "remove_pages", "params": {"pages": [2]}},
            {"tool": "unlock_pdf", "params": {"password": "old"}},
        ]
        ordered5 = order_actions_by_dependencies(_canonicalize_raw_actions(raw5))
        self.assertEqual(
            [a["tool"] for a in ordered5],
            ["unlock_pdf", "remove_pages", "add_page_numbers", "compress_pdf", "protect_pdf"],
        )

        state = SessionState(
            session_id="s1",
            document=DocumentInfo(
                filename="doc.pdf",
                page_count=7,
                size_bytes=50000,
                original_filename="doc.pdf",
                original_page_count=7,
                original_size_bytes=50000,
                pages=[
                    PagePreview(page_number=i, width_pt=595, height_pt=842, thumbnail_url="")
                    for i in range(1, 8)
                ],
            ),
        )
        planned = _normalize_actions(ordered, state, user_prompt="secure and odd pages")
        self.assertEqual([p.tool for p in planned], ["extract_pages", "protect_pdf"])
        self.assertEqual(planned[0].params["pages"], [1, 3, 5, 7])
        self.assertEqual(planned[0].estimated_impact, "7 -> 4 page(s)")

    def test_execute_odd_pages_then_protect_preserves_encryption_and_pages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mgr = SessionManager(root=root / "sessions")
            sid = mgr.create_session().session_id

            pdf_p = root / "seven.pdf"
            doc = fitz.open()
            for i in range(1, 8):
                page = doc.new_page()
                page.insert_text((72, 72), f"Page {i}")
            doc.save(pdf_p)
            doc.close()

            mgr.upload_pdf(sid, "seven.pdf", pdf_p.read_bytes())
            actions = [
                PlannedAction(
                    action_id="a1",
                    tool="extract_pages",
                    params={"pages": [1, 3, 5, 7]},
                    summary="Keep odd pages",
                ),
                PlannedAction(
                    action_id="a2",
                    tool="protect_pdf",
                    params={"user_password": "29092005", "allow_print": True, "allow_copy": False},
                    summary="Protect PDF",
                ),
            ]
            st = mgr.append_and_execute_plan(sid, actions, prompt="odd + protect")
            assert st.document is not None
            self.assertEqual(st.document.page_count, 4)

            cur_pdf = mgr.get_file_path(sid, "current/current.pdf")
            d = fitz.open(cur_pdf)
            try:
                self.assertTrue(d.needs_pass)
                self.assertTrue(d.authenticate("29092005"))
                self.assertEqual(len(d), 4)
                texts = [d[i].get_text("text").strip() for i in range(4)]
                self.assertEqual(texts, ["Page 1", "Page 3", "Page 5", "Page 7"])
            finally:
                d.close()


if __name__ == "__main__":
    unittest.main()
