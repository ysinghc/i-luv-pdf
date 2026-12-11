from __future__ import annotations

import json
import mimetypes
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pymupdf as fitz

from app.config import DATA_DIR
from app.models import (
    AuditEntry,
    DocumentInfo,
    OutputArtifact,
    PagePreview,
    PlannedAction,
    SessionState,
)
from app import pdf_ops


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SessionManager:
    def __init__(self, root: Path = DATA_DIR) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def _sdir(self, session_id: str) -> Path:
        safe = "".join(c for c in session_id if c.isalnum() or c in ("-", "_"))
        if not safe:
            raise ValueError("Invalid session id.")
        return self.root / safe

    def _meta_path(self, session_id: str) -> Path:
        return self._sdir(session_id) / "meta.json"

    def create_session(self) -> SessionState:
        with self._lock:
            sid = uuid.uuid4().hex[:12]
            sdir = self._sdir(sid)
            (sdir / "uploads").mkdir(parents=True, exist_ok=True)
            (sdir / "ops").mkdir(parents=True, exist_ok=True)
            (sdir / "current" / "thumbs").mkdir(parents=True, exist_ok=True)
            meta = {
                "session_id": sid,
                "original_pdf": None,
                "original_filename": None,
                "original_page_count": 0,
                "original_size_bytes": 0,
                "uploaded_images": [],
                "uploaded_pdfs": [],
                "uploaded_docs": [],
                "audit_trail": [],
                "pending_plan": [],
                "last_message": "",
            }
            self._save_meta(sid, meta)
            return self.get_state(sid)

    def _load_meta(self, session_id: str) -> dict[str, Any]:
        p = self._meta_path(session_id)
        if not p.exists():
            raise FileNotFoundError(f"Session {session_id} not found.")
        return json.loads(p.read_text(encoding="utf-8"))

    def _save_meta(self, session_id: str, meta: dict[str, Any]) -> None:
        self._meta_path(session_id).write_text(
            json.dumps(meta, indent=2), encoding="utf-8"
        )

    def get_file_path(self, session_id: str, rel_path: str) -> Path:
        sdir = self._sdir(session_id).resolve()
        target = (sdir / rel_path).resolve()
        if not str(target).startswith(str(sdir)) or not target.is_file():
            raise FileNotFoundError("File not found.")
        return target

    def _make_artifact(
        self,
        session_id: str,
        rel_path: str,
        kind: str,
        filename: str,
        mime_type: str,
        size_bytes: int,
        width: int | None = None,
        height: int | None = None,
        page_number: int | None = None,
        source_op_id: str | None = None,
    ) -> dict[str, Any]:
        return OutputArtifact(
            artifact_id=f"{kind}_{uuid.uuid4().hex[:8]}",
            kind=kind,  # type: ignore[arg-type]
            filename=filename,
            mime_type=mime_type,
            size_bytes=size_bytes,
            width=width,
            height=height,
            page_number=page_number,
            source_op_id=source_op_id,
            url=f"/api/sessions/{session_id}/files/{rel_path}",
            download_url=f"/api/sessions/{session_id}/files/{rel_path}?download=1&name={filename}",
        ).model_dump()

    def upload_pdf(self, session_id: str, filename: str, data: bytes) -> SessionState:
        with self._lock:
            meta = self._load_meta(session_id)
            sdir = self._sdir(session_id)

            orig_path = sdir / "original.pdf"
            orig_path.write_bytes(data)

            # Inspect without password initially; if encrypted, inspect gracefully
            try:
                info = pdf_ops.inspect_pdf(orig_path, sdir / "current" / "thumbs")
                page_count = info["page_count"]
                size_bytes = info["size_bytes"]
            except ValueError:
                page_count = 0
                size_bytes = orig_path.stat().st_size

            meta["original_pdf"] = "original.pdf"
            meta["original_filename"] = filename or "document.pdf"
            meta["original_page_count"] = page_count
            meta["original_size_bytes"] = size_bytes
            meta["audit_trail"] = []
            meta["pending_plan"] = []
            meta["last_message"] = (
                f"Uploaded {meta['original_filename']} ({page_count} pages, "
                f"{pdf_ops.format_bytes(size_bytes)})."
            )
            ops_dir = sdir / "ops"
            if ops_dir.exists():
                shutil.rmtree(ops_dir)
            ops_dir.mkdir(parents=True, exist_ok=True)

            self._save_meta(session_id, meta)
            return self.rebuild_state(session_id)

    def upload_images(
        self, session_id: str, files: list[tuple[str, bytes]]
    ) -> SessionState:
        with self._lock:
            meta = self._load_meta(session_id)
            sdir = self._sdir(session_id)
            uploads_dir = sdir / "uploads"
            uploads_dir.mkdir(parents=True, exist_ok=True)

            existing = meta.get("uploaded_images", [])
            for raw_name, data in files:
                clean_name = Path(raw_name).name or f"image_{len(existing)+1}.png"
                unique_name = f"{len(existing)+1:02d}_{clean_name}"
                out_path = uploads_dir / unique_name
                out_path.write_bytes(data)

                from PIL import Image, ImageOps

                with Image.open(out_path) as im:
                    im_t = ImageOps.exif_transpose(im)
                    w, h = im_t.size
                    fmt = (im.format or "PNG").lower()

                mime = "image/jpeg" if fmt in ("jpeg", "jpg") else "image/png"
                existing.append(
                    self._make_artifact(
                        session_id,
                        f"uploads/{unique_name}",
                        "image",
                        unique_name,
                        mime,
                        out_path.stat().st_size,
                        width=w,
                        height=h,
                    )
                )
            meta["uploaded_images"] = existing
            meta["last_message"] = f"Added {len(files)} image(s) to the workspace."
            self._save_meta(session_id, meta)
            return self.get_state(session_id)

    def upload_extra_files(
        self, session_id: str, files: list[tuple[str, bytes]]
    ) -> SessionState:
        """Accept extra PDFs (for merge/add_pages), images, or Office/HTML documents."""
        with self._lock:
            meta = self._load_meta(session_id)
            sdir = self._sdir(session_id)
            uploads_dir = sdir / "uploads"
            uploads_dir.mkdir(parents=True, exist_ok=True)

            img_batch: list[tuple[str, bytes]] = []
            added_names: list[str] = []

            for raw_name, data in files:
                clean_name = Path(raw_name).name or "upload.bin"
                ext = Path(clean_name).suffix.lower()
                if ext in (".png", ".jpg", ".jpeg"):
                    img_batch.append((clean_name, data))
                    continue

                if ext == ".pdf":
                    pdfs = meta.get("uploaded_pdfs", [])
                    unique = f"extra_{len(pdfs)+1:02d}_{clean_name}"
                    out_p = uploads_dir / unique
                    out_p.write_bytes(data)
                    pdfs.append(
                        self._make_artifact(
                            session_id,
                            f"uploads/{unique}",
                            "pdf",
                            unique,
                            "application/pdf",
                            out_p.stat().st_size,
                        )
                    )
                    meta["uploaded_pdfs"] = pdfs
                    added_names.append(clean_name)
                elif ext in (".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".html", ".htm"):
                    docs = meta.get("uploaded_docs", [])
                    unique = f"doc_{len(docs)+1:02d}_{clean_name}"
                    out_p = uploads_dir / unique
                    out_p.write_bytes(data)
                    mime = mimetypes.guess_type(clean_name)[0] or "application/octet-stream"
                    docs.append(
                        self._make_artifact(
                            session_id,
                            f"uploads/{unique}",
                            "doc",
                            unique,
                            mime,
                            out_p.stat().st_size,
                        )
                    )
                    meta["uploaded_docs"] = docs
                    added_names.append(clean_name)
                else:
                    raise ValueError(f"Unsupported file type: {clean_name}")

            self._save_meta(session_id, meta)
            if img_batch:
                self.upload_images(session_id, img_batch)
                added_names.extend(n for n, _ in img_batch)

            meta = self._load_meta(session_id)
            meta["last_message"] = f"Added workspace file(s): {', '.join(added_names)}."
            self._save_meta(session_id, meta)
            return self.get_state(session_id)

    def set_pending_plan(
        self, session_id: str, actions: list[PlannedAction], assistant_message: str
    ) -> SessionState:
        with self._lock:
            meta = self._load_meta(session_id)
            meta["pending_plan"] = [a.model_dump() for a in actions]
            meta["last_message"] = assistant_message
            self._save_meta(session_id, meta)
            return self.get_state(session_id)

    def clear_pending_plan(self, session_id: str) -> SessionState:
        with self._lock:
            meta = self._load_meta(session_id)
            meta["pending_plan"] = []
            self._save_meta(session_id, meta)
            return self.get_state(session_id)

    def append_and_execute_plan(
        self, session_id: str, actions: list[PlannedAction], prompt: str = ""
    ) -> SessionState:
        with self._lock:
            meta = self._load_meta(session_id)
            trail: list[dict[str, Any]] = meta.get("audit_trail", [])
            next_seq = (trail[-1]["seq"] + 1) if trail else 1

            for act in actions:
                op_id = f"op_{uuid.uuid4().hex[:8]}"
                entry = AuditEntry(
                    op_id=op_id,
                    seq=next_seq,
                    created_at=_now_iso(),
                    prompt=prompt,
                    tool=act.tool,
                    params=dict(act.params),
                    resolved_params=dict(act.params),
                    status="active",
                    summary=act.summary,
                )
                trail.append(entry.model_dump())
                next_seq += 1

            meta["audit_trail"] = trail
            meta["pending_plan"] = []
            self._save_meta(session_id, meta)
            return self.rebuild_state(session_id)

    def get_active_pdf_context(self, session_id: str) -> tuple[Path | None, str | None]:
        with self._lock:
            meta = self._load_meta(session_id)
            sdir = self._sdir(session_id)
            working_pdf = sdir / "current" / "current.pdf"
            return (working_pdf if working_pdf.exists() else None, meta.get("active_password"))

    def log_llm_trace(self, session_id: str, record: dict[str, Any]) -> None:
        try:
            trace_path = self._sdir(session_id) / "llm_trace.jsonl"
            with trace_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"ts": _now_iso(), **record}) + "\n")
        except Exception:
            pass

    def toggle_operation(
        self, session_id: str, op_id: str, action: str
    ) -> SessionState:
        with self._lock:
            meta = self._load_meta(session_id)
            found = False
            for item in meta.get("audit_trail", []):
                if item["op_id"] == op_id:
                    item["status"] = "reverted" if action == "revert" else "active"
                    item["status_reason"] = (
                        "Reverted by user" if action == "revert" else ""
                    )
                    found = True
                    break
            if not found:
                raise FileNotFoundError(f"Operation {op_id} not found.")
            self._save_meta(session_id, meta)
            return self.rebuild_state(session_id)

    def reset_to_original(self, session_id: str) -> SessionState:
        with self._lock:
            meta = self._load_meta(session_id)
            for item in meta.get("audit_trail", []):
                item["status"] = "reverted"
                item["status_reason"] = "Reset to original"
            meta["pending_plan"] = []
            self._save_meta(session_id, meta)
            return self.rebuild_state(session_id)

    def _artifact_paths(self, sdir: Path, items: list[dict[str, Any]]) -> list[Path]:
        paths: list[Path] = []
        for item in items:
            if "/files/" in item["url"]:
                rel = item["url"].split("/files/", 1)[1].split("?", 1)[0]
                p = sdir / rel
                if p.exists():
                    paths.append(p)
        return paths

    def rebuild_state(self, session_id: str) -> SessionState:
        """Deterministically replay all active operations from v0 for selective revert."""
        with self._lock:
            meta = self._load_meta(session_id)
            sdir = self._sdir(session_id)
            current_dir = sdir / "current"
            thumbs_dir = current_dir / "thumbs"
            current_dir.mkdir(parents=True, exist_ok=True)
            thumbs_dir.mkdir(parents=True, exist_ok=True)

            working_pdf = current_dir / "current.pdf"
            working_pdf.unlink(missing_ok=True)

            orig_rel = meta.get("original_pdf")
            orig_page_map: list[int] | None = None
            has_pdf = False
            active_password: str | None = None

            if orig_rel and (sdir / orig_rel).exists():
                shutil.copy2(sdir / orig_rel, working_pdf)
                has_pdf = True
                orig_count = meta.get("original_page_count", 0)
                orig_page_map = list(range(1, orig_count + 1)) if orig_count else None

            uploaded_images: list[dict[str, Any]] = meta.get("uploaded_images", [])
            uploaded_pdfs: list[dict[str, Any]] = meta.get("uploaded_pdfs", [])
            uploaded_docs: list[dict[str, Any]] = meta.get("uploaded_docs", [])
            generated_images: list[dict[str, Any]] = []
            generated_files: list[dict[str, Any]] = []
            generated_zips: list[dict[str, Any]] = []

            def require_pdf() -> None:
                if not has_pdf or not working_pdf.exists():
                    raise ValueError("Upload a PDF first to run this operation.")

            for op in meta.get("audit_trail", []):
                if op["status"] == "reverted":
                    op["artifacts"] = []
                    continue

                op["status"] = "active"
                op["status_reason"] = ""
                op["artifacts"] = []

                op_dir = sdir / "ops" / op["op_id"]
                if op_dir.exists():
                    shutil.rmtree(op_dir)
                op_dir.mkdir(parents=True, exist_ok=True)

                tool = op["tool"]
                params = dict(op.get("params") or {})
                resolved = dict(op.get("resolved_params") or params)

                pages_before = 0
                size_before = 0
                if has_pdf and working_pdf.exists():
                    try:
                        with pdf_ops.open_pdf_with_password(working_pdf, active_password) as d:
                            pages_before = len(d)
                    except Exception:
                        pages_before = 0
                    size_before = working_pdf.stat().st_size

                op["pages_before"] = pages_before
                op["pages_after"] = pages_before
                op["size_before"] = size_before
                op["size_after"] = size_before

                try:
                    # 1. Organize PDF
                    if tool in ("extract_pages", "keep_pages"):
                        require_pdf()
                        if "orig_pages" in resolved and orig_page_map is not None:
                            target_orig = set(resolved["orig_pages"])
                            pages_to_keep = [
                                idx + 1
                                for idx, orig_p in enumerate(orig_page_map)
                                if orig_p in target_orig
                            ]
                            if not pages_to_keep:
                                raise ValueError("Target pages were already removed.")
                        else:
                            pages_to_keep = pdf_ops.parse_page_spec(params.get("pages"), pages_before)
                            if orig_page_map is not None:
                                resolved["orig_pages"] = [
                                    orig_page_map[p - 1]
                                    for p in pages_to_keep
                                    if 1 <= p <= len(orig_page_map)
                                ]
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.extract_pages(
                            working_pdf, out_pdf, pages_to_keep, password=active_password
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        if orig_page_map is not None:
                            keep_set = set(pages_to_keep)
                            orig_page_map = [
                                orig_p for idx, orig_p in enumerate(orig_page_map) if (idx + 1) in keep_set
                            ]
                        op["pages_before"] = res["pages_before"]
                        op["pages_after"] = res["pages_after"]
                        op["size_before"] = res["size_before"]
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Extracted page(s) {', '.join(map(str, pages_to_keep))}"
                        op["details"] = f"{res['pages_before']} -> {res['pages_after']} pages · {pdf_ops.format_bytes(res['size_after'])}"

                    elif tool == "remove_pages":
                        require_pdf()
                        if "orig_pages" in resolved and orig_page_map is not None:
                            target_orig = set(resolved["orig_pages"])
                            pages_to_remove = [
                                idx + 1
                                for idx, orig_p in enumerate(orig_page_map)
                                if orig_p in target_orig
                            ]
                            if not pages_to_remove:
                                raise ValueError("Target pages were already removed.")
                        else:
                            pages_to_remove = pdf_ops.parse_page_spec(params.get("pages"), pages_before)
                            if orig_page_map is not None:
                                resolved["orig_pages"] = [
                                    orig_page_map[p - 1]
                                    for p in pages_to_remove
                                    if 1 <= p <= len(orig_page_map)
                                ]
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.remove_pages(
                            working_pdf, out_pdf, pages_to_remove, password=active_password
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        if orig_page_map is not None:
                            rem_set = set(pages_to_remove)
                            orig_page_map = [
                                orig_p for idx, orig_p in enumerate(orig_page_map) if (idx + 1) not in rem_set
                            ]
                        op["pages_before"] = res["pages_before"]
                        op["pages_after"] = res["pages_after"]
                        op["size_before"] = res["size_before"]
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Removed page(s) {', '.join(map(str, pages_to_remove))}"
                        op["details"] = f"{res['pages_before']} -> {res['pages_after']} pages · {pdf_ops.format_bytes(res['size_after'])}"

                    elif tool == "merge_pdfs":
                        extra = self._artifact_paths(sdir, uploaded_pdfs)
                        sources = ([working_pdf] if has_pdf and working_pdf.exists() else []) + extra
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.merge_pdfs(sources, out_pdf, password=active_password)
                        shutil.copy2(out_pdf, working_pdf)
                        has_pdf = True
                        orig_page_map = None
                        if not meta.get("original_filename"):
                            meta["original_filename"] = "merged.pdf"
                        op["pages_before"] = pages_before
                        op["pages_after"] = res["pages_after"]
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Merged {res['merged_files']} PDF files"
                        op["details"] = f"{res['pages_after']} pages · {pdf_ops.format_bytes(res['size_after'])}"

                    elif tool == "split_pdf":
                        require_pdf()
                        split_dir = op_dir / "split"
                        res = pdf_ops.split_pdf(
                            working_pdf,
                            split_dir,
                            mode=str(params.get("mode", "each_page")),
                            every_n=int(params.get("every_n") or 1),
                            ranges=params.get("ranges"),
                            prefix=f"step{op['seq']}",
                            password=active_password,
                        )
                        op_arts = []
                        for part in res["parts"]:
                            rel = f"ops/{op['op_id']}/split/{part['filename']}"
                            art = self._make_artifact(
                                session_id, rel, "pdf", part["filename"], "application/pdf", part["size_bytes"], source_op_id=op["op_id"]
                            )
                            op_arts.append(art)
                            generated_files.append(art)
                        zip_rel = f"ops/{op['op_id']}/split/{res['zip_filename']}"
                        zip_art = self._make_artifact(
                            session_id, zip_rel, "zip", res["zip_filename"], "application/zip", res["zip_size_bytes"], source_op_id=op["op_id"]
                        )
                        op_arts.append(zip_art)
                        generated_zips.append(zip_art)
                        op["artifacts"] = op_arts
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = size_before
                        op["summary"] = f"Split PDF into {res['part_count']} file(s)"
                        op["details"] = f"ZIP archive {pdf_ops.format_bytes(res['zip_size_bytes'])}"

                    elif tool in ("organize_pdf", "reorder_pages"):
                        require_pdf()
                        order = [int(x) for x in (params.get("order") or [])]
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.organize_pdf(working_pdf, out_pdf, order, password=active_password)
                        shutil.copy2(out_pdf, working_pdf)
                        orig_page_map = None
                        op["pages_before"] = res["pages_before"]
                        op["pages_after"] = res["pages_after"]
                        op["size_before"] = res["size_before"]
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Reordered pages ({res['order']})"
                        op["details"] = f"{res['pages_after']} pages · {pdf_ops.format_bytes(res['size_after'])}"

                    elif tool == "rotate_pdf":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.rotate_pdf(
                            working_pdf,
                            out_pdf,
                            angle=int(params.get("angle") or 90),
                            pages=params.get("pages", "all"),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = res["pages_before"]
                        op["pages_after"] = res["pages_after"]
                        op["size_before"] = res["size_before"]
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Rotated {len(res['rotated_pages'])} page(s) by {res['angle']}°"
                        op["details"] = f"Pages {', '.join(map(str, res['rotated_pages']))}"

                    elif tool == "add_pages":
                        require_pdf()
                        extra = self._artifact_paths(sdir, uploaded_pdfs)
                        if not extra:
                            raise ValueError("Upload an extra PDF first to insert pages from.")
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.add_pages(
                            working_pdf,
                            extra[-1],
                            out_pdf,
                            pages=params.get("pages", "all"),
                            insert_at=params.get("insert_at"),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        orig_page_map = None
                        op["pages_before"] = res["pages_before"]
                        op["pages_after"] = res["pages_after"]
                        op["size_before"] = res["size_before"]
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Inserted {len(res['inserted_pages'])} page(s) at page {res['insert_at']}"
                        op["details"] = f"{res['pages_before']} -> {res['pages_after']} pages"

                    elif tool == "reverse_pages":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.reverse_pages(working_pdf, out_pdf, password=active_password)
                        shutil.copy2(out_pdf, working_pdf)
                        if orig_page_map is not None:
                            orig_page_map = list(reversed(orig_page_map))
                        op["pages_before"] = res["pages_before"]
                        op["pages_after"] = res["pages_after"]
                        op["size_before"] = res["size_before"]
                        op["size_after"] = res["size_after"]
                        op["summary"] = "Reversed page order"
                        op["details"] = f"{res['pages_after']} pages"

                    elif tool == "duplicate_pages":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.duplicate_pages(
                            working_pdf,
                            out_pdf,
                            pages=params.get("pages", [1]),
                            copies=int(params.get("copies") or 1),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        orig_page_map = None
                        op["pages_before"] = res["pages_before"]
                        op["pages_after"] = res["pages_after"]
                        op["size_before"] = res["size_before"]
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Duplicated page(s) {', '.join(map(str, res['duplicated_pages']))}"
                        op["details"] = f"{res['pages_before']} -> {res['pages_after']} pages"

                    # 2. Optimize PDF
                    elif tool == "compress_pdf":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.compress_pdf(
                            working_pdf,
                            out_pdf,
                            preset=str(params.get("preset", "balanced")),
                            dpi=params.get("dpi"),
                            quality=params.get("quality"),
                            rasterize=bool(params.get("rasterize", False)),
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = res["size_before"]
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Compressed PDF ({res['preset'].replace('_', ' ')}, {res['dpi']} DPI)"
                        op["details"] = f"{pdf_ops.format_bytes(res['size_before'])} -> {pdf_ops.format_bytes(res['size_after'])} ({res['saved_pct']}% smaller)"

                    elif tool == "repair_pdf":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.repair_pdf(working_pdf, out_pdf)
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = res["pages"]
                        op["size_before"] = res["size_before"]
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Repaired PDF ({res['method']})"
                        op["details"] = f"{res['pages']} pages · {pdf_ops.format_bytes(res['size_after'])}"

                    elif tool == "ocr_pdf":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.ocr_pdf(
                            working_pdf,
                            out_pdf,
                            force=bool(params.get("force", False)),
                            dpi=int(params.get("dpi") or 200),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = res["pages"]
                        op["size_before"] = res["size_before"]
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"OCR applied to {res['ocred_pages']} page(s)"
                        op["details"] = f"Recognized {res['words_recognized']} word(s)"

                    elif tool == "flatten_pdf":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.flatten_pdf(working_pdf, out_pdf, password=active_password)
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = res["pages"]
                        op["size_before"] = res["size_before"]
                        op["size_after"] = res["size_after"]
                        op["summary"] = "Flattened forms and annotations"
                        op["details"] = f"Baked {res['flattened_items']} item(s) · {pdf_ops.format_bytes(res['size_after'])}"

                    elif tool == "remove_blank_pages":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.remove_blank_pages(
                            working_pdf,
                            out_pdf,
                            threshold=float(params.get("threshold") or 0.995),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        orig_page_map = None
                        op["pages_before"] = res["pages_before"]
                        op["pages_after"] = res["pages_after"]
                        op["size_before"] = res["size_before"]
                        op["size_after"] = res["size_after"]
                        removed = res["removed_pages"]
                        op["summary"] = f"Removed {len(removed)} blank page(s)"
                        op["details"] = f"Removed {removed or 'none'} · {res['pages_before']} -> {res['pages_after']} pages"

                    elif tool == "pdf_to_grayscale":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.pdf_to_grayscale(
                            working_pdf,
                            out_pdf,
                            dpi=int(params.get("dpi") or 150),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = res["pages"]
                        op["size_before"] = res["size_before"]
                        op["size_after"] = res["size_after"]
                        op["summary"] = "Converted PDF to grayscale"
                        op["details"] = f"{pdf_ops.format_bytes(res['size_after'])} ({res['method']})"

                    # 3. Convert PDF (exports)
                    elif tool in ("pdf_to_images", "pdf_to_jpg", "pdf_to_png"):
                        require_pdf()
                        fmt = "jpeg" if tool == "pdf_to_jpg" else ("png" if tool == "pdf_to_png" else str(params.get("format", "png")))
                        img_dir = op_dir / "images"
                        res = pdf_ops.pdf_to_images(
                            working_pdf,
                            img_dir,
                            fmt=fmt,
                            pages=params.get("pages", "all"),
                            dpi=int(params.get("dpi") or 150),
                            quality=int(params.get("quality") or 88),
                            prefix=f"step{op['seq']}_page",
                            password=active_password,
                        )
                        op_arts = []
                        for item in res["images"]:
                            rel = f"ops/{op['op_id']}/images/{item['filename']}"
                            art = self._make_artifact(
                                session_id, rel, "image", item["filename"], item["mime_type"],
                                item["size_bytes"], width=item["width"], height=item["height"],
                                page_number=item["page_number"], source_op_id=op["op_id"],
                            )
                            op_arts.append(art)
                            generated_images.append(art)
                        zip_rel = f"ops/{op['op_id']}/images/{res['zip_filename']}"
                        zip_art = self._make_artifact(
                            session_id, zip_rel, "zip", res["zip_filename"], "application/zip",
                            res["zip_size_bytes"], source_op_id=op["op_id"],
                        )
                        op_arts.append(zip_art)
                        generated_zips.append(zip_art)
                        op["artifacts"] = op_arts
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = size_before
                        op["summary"] = f"Exported {len(res['images'])} page(s) to {res['format'].upper()}"
                        op["details"] = f"Pages {', '.join(map(str, res['pages']))} · ZIP {pdf_ops.format_bytes(res['zip_size_bytes'])}"

                    elif tool in ("pdf_to_word", "pdf_to_excel", "pdf_to_powerpoint", "pdf_to_html", "pdf_to_text", "pdf_to_markdown"):
                        require_pdf()
                        stem = Path(meta.get("original_filename") or "document").stem
                        ext_map = {
                            "pdf_to_word": ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
                            "pdf_to_excel": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                            "pdf_to_powerpoint": ("pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
                            "pdf_to_html": ("html", "text/html"),
                            "pdf_to_text": ("txt", "text/plain"),
                            "pdf_to_markdown": ("md", "text/markdown"),
                        }
                        ext, mime = ext_map[tool]
                        fname = f"{stem}_step{op['seq']}.{ext}"
                        out_f = op_dir / fname
                        if tool == "pdf_to_word":
                            res = pdf_ops.pdf_to_word(working_pdf, out_f, password=active_password)
                            detail = f"DOCX via {res['method']}"
                        elif tool == "pdf_to_excel":
                            res = pdf_ops.pdf_to_excel(working_pdf, out_f, password=active_password)
                            detail = f"{res['tables_found']} table(s), {res['sheets']} sheet(s)"
                        elif tool == "pdf_to_powerpoint":
                            res = pdf_ops.pdf_to_powerpoint(working_pdf, out_f, dpi=int(params.get("dpi") or 160), password=active_password)
                            detail = f"{res['slides']} slide(s)"
                        elif tool == "pdf_to_html":
                            res = pdf_ops.pdf_to_html(working_pdf, out_f, password=active_password)
                            detail = f"{res['pages']} page(s)"
                        elif tool == "pdf_to_text":
                            res = pdf_ops.pdf_to_text(working_pdf, out_f, password=active_password)
                            detail = f"{res['chars']} chars"
                        else:
                            res = pdf_ops.pdf_to_markdown(working_pdf, out_f, password=active_password)
                            detail = f"{res['chars']} chars"

                        art = self._make_artifact(
                            session_id, f"ops/{op['op_id']}/{fname}", "doc", fname, mime,
                            out_f.stat().st_size, source_op_id=op["op_id"],
                        )
                        op["artifacts"] = [art]
                        generated_files.append(art)
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = size_before
                        op["summary"] = f"Converted PDF to {ext.upper()}"
                        op["details"] = f"{detail} · {pdf_ops.format_bytes(out_f.stat().st_size)}"

                    elif tool == "pdf_to_pdfa":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.pdf_to_pdfa(working_pdf, out_pdf, level=int(params.get("level") or 2))
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = res["pages"]
                        op["size_before"] = size_before
                        op["size_after"] = res["size_bytes"]
                        op["summary"] = f"Converted to {res['pdfa_level']}"
                        op["details"] = f"{res['pages']} pages · {pdf_ops.format_bytes(res['size_bytes'])}"

                    # 3b. Other formats to PDF
                    elif tool in ("word_to_pdf", "excel_to_pdf", "powerpoint_to_pdf"):
                        ext_filter = {
                            "word_to_pdf": (".doc", ".docx"),
                            "excel_to_pdf": (".xls", ".xlsx"),
                            "powerpoint_to_pdf": (".ppt", ".pptx"),
                        }[tool]
                        doc_paths = [p for p in self._artifact_paths(sdir, uploaded_docs) if p.suffix.lower() in ext_filter]
                        if not doc_paths:
                            raise ValueError(f"Upload a {'/'.join(ext_filter)} file first.")
                        target_name = params.get("filename")
                        src_file = next((p for p in doc_paths if target_name and target_name in p.name), doc_paths[-1])
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.office_to_pdf(src_file, out_pdf)
                        shutil.copy2(out_pdf, working_pdf)
                        has_pdf = True
                        orig_page_map = None
                        if not meta.get("original_filename"):
                            meta["original_filename"] = f"{src_file.stem}.pdf"
                        op["pages_before"] = pages_before
                        op["pages_after"] = res["pages"]
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Converted {src_file.name} to PDF"
                        op["details"] = f"{res['pages']} pages · {pdf_ops.format_bytes(res['size_after'])}"

                    elif tool in ("images_to_pdf", "jpg_to_pdf", "png_to_pdf", "scan_to_pdf"):
                        source = str(params.get("source", "all")).lower()
                        if source == "uploaded":
                            pool = uploaded_images
                        elif source == "generated":
                            pool = generated_images
                        else:
                            pool = uploaded_images if uploaded_images else generated_images
                            if uploaded_images and generated_images and source == "all":
                                pool = uploaded_images + generated_images
                        selected_paths = self._artifact_paths(sdir, pool)
                        if not selected_paths:
                            raise ValueError("No images available to convert to PDF.")
                        out_pdf = op_dir / "output.pdf"
                        if tool == "scan_to_pdf":
                            res = pdf_ops.scan_to_pdf(
                                selected_paths,
                                out_pdf,
                                page_size=str(params.get("page_size", "A4")),
                                grayscale=bool(params.get("grayscale", True)),
                            )
                            op["summary"] = f"Enhanced & converted {res['image_count']} scan(s) to PDF"
                        else:
                            res = pdf_ops.images_to_pdf(
                                selected_paths,
                                out_pdf,
                                page_size=str(params.get("page_size", "fit")),
                                orientation=str(params.get("orientation", "auto")),
                                margin_mm=float(params.get("margin_mm") or 0.0),
                            )
                            op["summary"] = f"Created PDF from {res['image_count']} image(s)"
                        shutil.copy2(out_pdf, working_pdf)
                        has_pdf = True
                        orig_page_map = None
                        if not meta.get("original_filename"):
                            meta["original_filename"] = "images_bundle.pdf"
                        op["pages_before"] = pages_before
                        op["pages_after"] = res["page_count"]
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["details"] = f"{res['page_count']} pages · {pdf_ops.format_bytes(res['size_after'])}"

                    elif tool == "html_to_pdf":
                        html_files = [p for p in self._artifact_paths(sdir, uploaded_docs) if p.suffix.lower() in (".html", ".htm")]
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.html_to_pdf(
                            out_pdf,
                            html_file=html_files[-1] if html_files else None,
                            html_content=params.get("html"),
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        has_pdf = True
                        orig_page_map = None
                        if not meta.get("original_filename"):
                            meta["original_filename"] = "webpage.pdf"
                        op["pages_before"] = pages_before
                        op["pages_after"] = res["pages"]
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["summary"] = "Converted HTML to PDF"
                        op["details"] = f"{res['pages']} pages · {pdf_ops.format_bytes(res['size_after'])}"

                    # 4. Edit PDF
                    elif tool == "edit_pdf":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.edit_pdf(
                            working_pdf,
                            out_pdf,
                            find_text=params.get("find_text"),
                            replace_text=params.get("replace_text"),
                            add_text=params.get("add_text"),
                            page=int(params.get("page") or 1),
                            x=float(params.get("x") or 72.0),
                            y=float(params.get("y") or 72.0),
                            font_size=float(params.get("font_size") or 12.0),
                            color=str(params.get("color") or "black"),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Edited PDF text ({res['edits']} change(s))"
                        op["details"] = pdf_ops.format_bytes(res["size_after"])

                    elif tool == "add_page_numbers":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.add_page_numbers(
                            working_pdf,
                            out_pdf,
                            position=str(params.get("position", "bottom-center")),
                            start_number=int(params.get("start_number") or 1),
                            fmt=str(params.get("format", "Page {n} of {total}")),
                            font_size=float(params.get("font_size") or 10.0),
                            pages=params.get("pages", "all"),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Added page numbers ({res['position']})"
                        op["details"] = f"{res['pages']} page(s) numbered"

                    elif tool == "add_watermark":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        up_imgs = self._artifact_paths(sdir, uploaded_images)
                        use_img = up_imgs[-1] if (params.get("use_image") and up_imgs) else None
                        res = pdf_ops.add_watermark(
                            working_pdf,
                            out_pdf,
                            text=str(params.get("text", "CONFIDENTIAL")),
                            image_path=use_img,
                            opacity=float(params.get("opacity") or 0.22),
                            angle=float(params.get("angle") or 45.0),
                            font_size=float(params.get("font_size") or 44.0),
                            color=str(params.get("color") or "gray"),
                            pages=params.get("pages", "all"),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Added watermark “{res['text']}”"
                        op["details"] = f"{res['pages']} page(s)"

                    elif tool == "crop_pdf":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.crop_pdf(
                            working_pdf,
                            out_pdf,
                            margin_mm=float(params.get("margin_mm") or 12.0),
                            left_mm=params.get("left_mm"),
                            top_mm=params.get("top_mm"),
                            right_mm=params.get("right_mm"),
                            bottom_mm=params.get("bottom_mm"),
                            pages=params.get("pages", "all"),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["summary"] = "Cropped PDF page margins"
                        op["details"] = f"{res['pages']} page(s) cropped"

                    elif tool == "add_header_footer":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.add_header_footer(
                            working_pdf,
                            out_pdf,
                            header=str(params.get("header") or ""),
                            footer=str(params.get("footer") or ""),
                            font_size=float(params.get("font_size") or 9.5),
                            align=str(params.get("align") or "center"),
                            pages=params.get("pages", "all"),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["summary"] = "Added header/footer"
                        op["details"] = f"{res['pages']} page(s)"

                    elif tool == "sign_pdf":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        up_imgs = self._artifact_paths(sdir, uploaded_images)
                        sig_img = up_imgs[-1] if (params.get("use_image") and up_imgs) else None
                        res = pdf_ops.sign_pdf(
                            working_pdf,
                            out_pdf,
                            signer_name=str(params.get("signer_name") or "Signed"),
                            image_path=sig_img,
                            page=int(params.get("page") or -1),
                            position=str(params.get("position") or "bottom-right"),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Signed page {res['page']} as {res['signer']}"
                        op["details"] = pdf_ops.format_bytes(res["size_after"])

                    elif tool == "stamp_pdf":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.stamp_pdf(
                            working_pdf,
                            out_pdf,
                            label=str(params.get("label") or "APPROVED"),
                            color=str(params.get("color") or "red"),
                            position=str(params.get("position") or "top-right"),
                            pages=params.get("pages", "all"),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Stamped “{res['label']}”"
                        op["details"] = f"{res['pages']} page(s)"

                    elif tool == "highlight_pdf":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.highlight_pdf(
                            working_pdf,
                            out_pdf,
                            text=str(params.get("text") or ""),
                            color=str(params.get("color") or "yellow"),
                            pages=params.get("pages", "all"),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Highlighted “{res['query']}” ({res['matches']} match(es))"
                        op["details"] = pdf_ops.format_bytes(res["size_after"])

                    elif tool == "redact_pdf":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.redact_pdf(
                            working_pdf,
                            out_pdf,
                            terms=params.get("terms"),
                            patterns=params.get("patterns"),
                            pages=params.get("pages", "all"),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Redacted {res['redactions']} sensitive item(s)"
                        op["details"] = pdf_ops.format_bytes(res["size_after"])

                    # 5. Security
                    elif tool == "protect_pdf":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        pw = str(params.get("user_password") or params.get("password") or "")
                        res = pdf_ops.protect_pdf(
                            working_pdf,
                            out_pdf,
                            user_password=pw,
                            owner_password=params.get("owner_password"),
                            allow_print=bool(params.get("allow_print", True)),
                            allow_copy=bool(params.get("allow_copy", False)),
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        active_password = pw
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["summary"] = "Password-protected PDF (AES-256)"
                        op["details"] = f"Print: {res['allow_print']}, Copy: {res['allow_copy']}"

                    elif tool == "unlock_pdf":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        pw = str(params.get("password") or active_password or "")
                        res = pdf_ops.unlock_pdf(working_pdf, out_pdf, password=pw)
                        shutil.copy2(out_pdf, working_pdf)
                        active_password = None
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["summary"] = "Unlocked PDF (removed password)"
                        op["details"] = pdf_ops.format_bytes(res["size_after"])

                    elif tool == "digital_sign_pdf":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.digital_sign_pdf(
                            working_pdf,
                            out_pdf,
                            signer_name=str(params.get("signer_name") or "Folio User"),
                            reason=str(params.get("reason") or "Document approval"),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["summary"] = f"Digitally signed ({res['algorithm']})"
                        op["details"] = f"Signer: {res['signer']}"

                    elif tool == "metadata_editor":
                        require_pdf()
                        out_pdf = op_dir / "output.pdf"
                        res = pdf_ops.metadata_editor(
                            working_pdf,
                            out_pdf,
                            title=params.get("title"),
                            author=params.get("author"),
                            subject=params.get("subject"),
                            keywords=params.get("keywords"),
                            creator=params.get("creator"),
                            strip_all=bool(params.get("strip_all", False)),
                            password=active_password,
                        )
                        shutil.copy2(out_pdf, working_pdf)
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = res["size_after"]
                        op["summary"] = "Stripped all metadata" if res["stripped"] else "Updated document metadata"
                        op["details"] = pdf_ops.format_bytes(res["size_after"])

                    elif tool == "security_check":
                        require_pdf()
                        fname = f"security_report_step{op['seq']}.json"
                        rep_path = op_dir / fname
                        rep = pdf_ops.security_check(working_pdf, rep_path, password=active_password)
                        art = self._make_artifact(
                            session_id, f"ops/{op['op_id']}/{fname}", "report", fname,
                            "application/json", rep_path.stat().st_size, source_op_id=op["op_id"],
                        )
                        op["artifacts"] = [art]
                        generated_files.append(art)
                        op["pages_before"] = pages_before
                        op["pages_after"] = pages_before
                        op["size_before"] = size_before
                        op["size_after"] = size_before
                        op["summary"] = "Completed PDF security inspection"
                        op["details"] = (
                            f"Encrypted: {rep['encrypted']} · JS: {rep['embedded_javascript_objects']} · "
                            f"Sigs: {rep['digital_signatures']} · Metadata keys: {len(rep['metadata_present'])}"
                        )

                    else:
                        raise ValueError(f"Unknown tool: {tool}")

                    op["resolved_params"] = resolved

                except Exception as exc:
                    op["status"] = "conflict"
                    op["status_reason"] = str(exc)
                    op["details"] = f"Skipped during replay: {exc}"

            meta["generated_images"] = generated_images
            meta["generated_files"] = generated_files
            meta["generated_zips"] = generated_zips
            meta["active_password"] = active_password
            self._save_meta(session_id, meta)

            if has_pdf and working_pdf.exists():
                try:
                    pdf_ops.inspect_pdf(
                        working_pdf, thumbs_dir, orig_page_map, password=active_password
                    )
                except ValueError:
                    for old in thumbs_dir.glob("page_*.png"):
                        old.unlink(missing_ok=True)
            else:
                for old in thumbs_dir.glob("page_*.png"):
                    old.unlink(missing_ok=True)

            return self.get_state(session_id)

    def get_state(self, session_id: str) -> SessionState:
        with self._lock:
            meta = self._load_meta(session_id)
            sdir = self._sdir(session_id)
            working_pdf = sdir / "current" / "current.pdf"
            thumbs_dir = sdir / "current" / "thumbs"
            active_password = meta.get("active_password")

            doc_info: DocumentInfo | None = None
            if working_pdf.exists():
                previews: list[PagePreview] = []
                page_count = 0
                try:
                    with pdf_ops.open_pdf_with_password(working_pdf, active_password) as d:
                        page_count = len(d)
                        for idx in range(page_count):
                            page = d[idx]
                            rect = page.rect
                            txt = " ".join((page.get_text("text") or "").split())[:160]
                            thumb = f"page_{idx + 1}.png"
                            if not (thumbs_dir / thumb).exists():
                                pdf_ops.inspect_pdf(working_pdf, thumbs_dir, password=active_password)
                            previews.append(
                                PagePreview(
                                    page_number=idx + 1,
                                    width_pt=round(float(rect.width), 1),
                                    height_pt=round(float(rect.height), 1),
                                    text_snippet=txt,
                                    thumbnail_url=(
                                        f"/api/sessions/{session_id}/files/current/thumbs/{thumb}"
                                        f"?v={int(working_pdf.stat().st_mtime_ns)}"
                                    ),
                                )
                            )
                except ValueError:
                    page_count = meta.get("original_page_count") or 0

                orig_name = meta.get("original_filename") or "document.pdf"
                stem = Path(orig_name).stem
                out_name = f"{stem}_edited.pdf" if meta.get("audit_trail") else orig_name
                doc_info = DocumentInfo(
                    filename=out_name,
                    page_count=page_count,
                    size_bytes=working_pdf.stat().st_size,
                    original_filename=orig_name,
                    original_page_count=meta.get("original_page_count") or page_count,
                    original_size_bytes=meta.get("original_size_bytes")
                    or working_pdf.stat().st_size,
                    pages=previews,
                    pdf_url=f"/api/sessions/{session_id}/files/current/current.pdf?v={int(working_pdf.stat().st_mtime_ns)}",
                    download_url=f"/api/sessions/{session_id}/files/current/current.pdf?download=1&name={out_name}",
                )

            return SessionState(
                session_id=session_id,
                document=doc_info,
                uploaded_images=[OutputArtifact(**x) for x in meta.get("uploaded_images", [])],
                uploaded_pdfs=[OutputArtifact(**x) for x in meta.get("uploaded_pdfs", [])],
                uploaded_docs=[OutputArtifact(**x) for x in meta.get("uploaded_docs", [])],
                generated_images=[OutputArtifact(**x) for x in meta.get("generated_images", [])],
                generated_files=[OutputArtifact(**x) for x in meta.get("generated_files", [])],
                generated_zips=[OutputArtifact(**x) for x in meta.get("generated_zips", [])],
                audit_trail=[AuditEntry(**x) for x in meta.get("audit_trail", [])],
                pending_plan=[PlannedAction(**x) for x in meta.get("pending_plan", [])],
                last_message=meta.get("last_message", ""),
            )
