from __future__ import annotations

import io
import unittest
from pathlib import Path
import tempfile

import shutil
import pymupdf as fitz
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app import pdf_ops
from app.llm_agent import _canonicalize_raw_actions, _extract_json_actions, _normalize_actions
from app.main import app, store
from app.models import PlannedAction
from app.session_store import SessionManager


def make_sample_pdf(path: Path, num_pages: int = 4) -> None:
    doc = fitz.open()
    for i in range(1, num_pages + 1):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 80), f"Sample Page {i}", fontsize=24)
        # Embed a high-res noisy raster image so compression achieves real size savings
        img = Image.new("RGB", (900, 600), (240, 240, 240))
        draw = ImageDraw.Draw(img)
        for x in range(0, 900, 12):
            draw.line([(x, 0), (900 - x, 600)], fill=(30 + i * 35, 90, 200), width=3)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        page.insert_image(fitz.Rect(72, 130, 520, 460), stream=buf.getvalue())
    doc.save(path)
    doc.close()


def make_sample_image(path: Path, color: tuple[int, int, int]) -> None:
    img = Image.new("RGB", (400, 300), color)
    img.save(path, format="PNG")


class PdfOpsAndRevertTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.manager = SessionManager(root=self.root / "sessions")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_core_tools_and_selective_revert(self) -> None:
        state = self.manager.create_session()
        sid = state.session_id

        sample_pdf = self.root / "sample.pdf"
        make_sample_pdf(sample_pdf, num_pages=4)
        state = self.manager.upload_pdf(sid, "sample.pdf", sample_pdf.read_bytes())
        assert state.document is not None
        self.assertEqual(state.document.page_count, 4)
        orig_size = state.document.size_bytes

        # Plan 3 operations: remove page 2, compress extreme, export png
        plan = [
            PlannedAction(
                action_id="a1",
                tool="remove_pages",
                params={"pages": [2]},
                summary="Remove page 2",
            ),
            PlannedAction(
                action_id="a2",
                tool="compress_pdf",
                params={"preset": "extreme"},
                summary="Compress extreme",
            ),
            PlannedAction(
                action_id="a3",
                tool="pdf_to_images",
                params={"format": "png", "pages": "1-2", "dpi": 100},
                summary="Export pages 1-2 to PNG",
            ),
        ]
        state = self.manager.append_and_execute_plan(
            sid, plan, prompt="Remove page 2, extreme compress, export 1-2 as png"
        )
        assert state.document is not None
        self.assertEqual(state.document.page_count, 3)
        self.assertLess(state.document.size_bytes, orig_size)
        compressed_size = state.document.size_bytes
        self.assertEqual(len(state.generated_images), 2)
        self.assertEqual(len(state.generated_zips), 1)

        # Selective revert ONLY step #2 (compression), keeping #1 (page removal) and #3 (png export)!
        op_compress_id = state.audit_trail[1].op_id
        state = self.manager.toggle_operation(sid, op_compress_id, "revert")
        assert state.document is not None
        self.assertEqual(state.audit_trail[1].status, "reverted")
        self.assertEqual(state.audit_trail[0].status, "active")
        self.assertEqual(state.audit_trail[2].status, "active")
        self.assertEqual(state.document.page_count, 3)
        # Without compression, size should jump back up above the compressed size
        self.assertGreater(state.document.size_bytes, compressed_size)
        self.assertEqual(len(state.generated_images), 2)

        # Re-apply step #2
        state = self.manager.toggle_operation(sid, op_compress_id, "reapply")
        assert state.document is not None
        self.assertEqual(state.audit_trail[1].status, "active")
        self.assertLessEqual(state.document.size_bytes, compressed_size + 1024)

        # Selective revert step #1 (remove page 2) -> back to 4 pages, compression still active
        op_remove_id = state.audit_trail[0].op_id
        state = self.manager.toggle_operation(sid, op_remove_id, "revert")
        assert state.document is not None
        self.assertEqual(state.document.page_count, 4)
        self.assertEqual(state.audit_trail[1].status, "active")

        # Also test keep_pages + selective revert
        keep_plan = [
            PlannedAction(
                action_id="k1",
                tool="keep_pages",
                params={"pages": [4]},
                summary="Keep only page 4",
            )
        ]
        state = self.manager.append_and_execute_plan(
            sid, keep_plan, prompt="I just want the last page"
        )
        assert state.document is not None
        self.assertEqual(state.document.page_count, 1)

        op_keep_id = state.audit_trail[-1].op_id
        state = self.manager.toggle_operation(sid, op_keep_id, "revert")
        assert state.document is not None
        self.assertEqual(state.document.page_count, 4)

        # Reset all
        state = self.manager.reset_to_original(sid)
        assert state.document is not None
        self.assertEqual(state.document.page_count, 4)
        self.assertEqual(state.document.size_bytes, orig_size)
        self.assertEqual(len(state.generated_images), 0)

    def test_images_to_pdf_vice_versa(self) -> None:
        state = self.manager.create_session()
        sid = state.session_id

        img1 = self.root / "one.png"
        img2 = self.root / "two.png"
        make_sample_image(img1, (200, 40, 40))
        make_sample_image(img2, (40, 100, 200))

        state = self.manager.upload_images(
            sid, [("one.png", img1.read_bytes()), ("two.png", img2.read_bytes())]
        )
        self.assertEqual(len(state.uploaded_images), 2)
        self.assertIsNone(state.document)

        plan = [
            PlannedAction(
                action_id="i1",
                tool="images_to_pdf",
                params={"source": "uploaded", "page_size": "A4"},
                summary="Combine uploaded images into A4 PDF",
            )
        ]
        state = self.manager.append_and_execute_plan(sid, plan, prompt="images to A4 pdf")
        assert state.document is not None
        self.assertEqual(state.document.page_count, 2)

        # Now export that PDF to JPEG!
        plan2 = [
            PlannedAction(
                action_id="i2",
                tool="pdf_to_images",
                params={"format": "jpeg", "pages": "all", "dpi": 100, "quality": 80},
                summary="Export to JPEG",
            )
        ]
        state = self.manager.append_and_execute_plan(sid, plan2, prompt="to jpeg")
        self.assertEqual(len(state.generated_images), 2)
        self.assertTrue(
            all(img.mime_type == "image/jpeg" for img in state.generated_images)
        )

    def test_json_recovery_and_normalization(self) -> None:
        # Simulate truncated stream followed by continuation chunk
        raw = '[{"tool":"remove_pages","params":{"pages":[2,4]}},{"tool":"compress_pdf","params":{"preset"\n[{"tool":"compress_pdf","params":{"preset":"balanced"}}]'
        extracted = _extract_json_actions(raw)
        self.assertEqual(len(extracted), 2)
        state = self.manager.create_session()
        sample_pdf = self.root / "s.pdf"
        make_sample_pdf(sample_pdf, num_pages=5)
        state = self.manager.upload_pdf(session_id=state.session_id, filename="s.pdf", data=sample_pdf.read_bytes())
        planned = _normalize_actions(extracted, state)
        self.assertEqual(len(planned), 2)
        self.assertEqual(planned[0].params["pages"], [2, 4])
        self.assertEqual(planned[1].params["preset"], "balanced")

        # Also test missing closing brace quirk observed on 2B model + extreme preset override
        quirky = '[{"tool":"compress_pdf","params":{"preset":"extreme","dpi":150,"quality":88}},{"tool":"pdf_to_images","params":{"format":"png","pages":"1","dpi":150,"quality":88}]}'
        extracted2 = _extract_json_actions(quirky)
        self.assertEqual(len(extracted2), 2)
        planned2 = _normalize_actions(extracted2, state, user_prompt="Compress extreme and export page 1 as png")
        self.assertEqual(len(planned2), 2)
        self.assertEqual(planned2[0].params["dpi"], 96)
        self.assertEqual(planned2[0].params["quality"], 45)
        self.assertEqual(planned2[1].tool, "pdf_to_png")

        # Reject invalid remove_pages deleting all pages
        all_del = _normalize_actions(
            [{"tool": "remove_pages", "params": {"pages": [1, 2, 3, 4, 5]}}],
            state,
        )
        self.assertEqual(all_del, [])

        # Canonicalize legacy action key & format aliases cleanly
        canon = _canonicalize_raw_actions([{"action": "pdf_to_word", "params": {}}])
        self.assertEqual(canon[0]["tool"], "pdf_to_word")

    def test_fastapi_endpoints(self) -> None:
        client = TestClient(app)
        try:
            res = client.post("/api/sessions")
            self.assertEqual(res.status_code, 200)
            sid = res.json()["session_id"]
        except Exception:
            raise
        try:
            sample_pdf = self.root / "api.pdf"
            make_sample_pdf(sample_pdf, num_pages=3)
            up = client.post(
                f"/api/sessions/{sid}/upload-pdf",
                files={"file": ("api.pdf", sample_pdf.read_bytes(), "application/pdf")},
            )
            self.assertEqual(up.status_code, 200)
            self.assertEqual(up.json()["document"]["page_count"], 3)

            exec_res = client.post(
                f"/api/sessions/{sid}/execute",
                json={
                    "prompt": "Remove page 2",
                    "actions": [
                        {
                            "action_id": "x1",
                            "tool": "remove_pages",
                            "params": {"pages": [2]},
                            "summary": "Remove page 2",
                        }
                    ],
                },
            )
            self.assertEqual(exec_res.status_code, 200)
            body = exec_res.json()
            self.assertEqual(body["document"]["page_count"], 2)
            op_id = body["audit_trail"][0]["op_id"]

            rev_res = client.post(
                f"/api/sessions/{sid}/operations/{op_id}",
                json={"action": "revert"},
            )
            self.assertEqual(rev_res.status_code, 200)
            self.assertEqual(rev_res.json()["document"]["page_count"], 3)

            dl_res = client.get(body["document"]["download_url"])
            self.assertEqual(dl_res.status_code, 200)
            self.assertTrue(dl_res.content.startswith(b"%PDF"))
        finally:
            shutil.rmtree(store.root / sid, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
