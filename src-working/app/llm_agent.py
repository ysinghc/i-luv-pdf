from __future__ import annotations

import asyncio
import json
import re
import uuid
from pathlib import Path
from typing import Any, AsyncGenerator

import httpx

from app.config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, LLM_TIMEOUT_SECONDS
from app.models import PlannedAction, SessionState
from app import pdf_ops
from app.tool_registry import (
    ALIAS_MAP,
    RETRIEVER,
    TOOL_BY_NAME,
    TOOL_CATALOG,
    build_react_system_prompt,
    order_actions_by_dependencies,
)

INSPECT_TOOLS = {"search_pdf", "read_page", "search_tools"}


def build_user_context(prompt: str, state: SessionState) -> str:
    parts: list[str] = []
    if state.document:
        d = state.document
        parts.append(
            f"PDF:{d.filename}({d.page_count}p,last={d.page_count},{pdf_ops.format_bytes(d.size_bytes)})"
        )
    else:
        parts.append("PDF:none")

    if state.uploaded_pdfs:
        parts.append(f"ExtraPDFs:{len(state.uploaded_pdfs)}")
    if state.uploaded_images:
        parts.append(f"UploadedImgs:{len(state.uploaded_images)}")
    if state.uploaded_docs:
        names = ",".join(d.filename for d in state.uploaded_docs[:4])
        parts.append(f"Docs:{names}")
    if state.generated_images:
        parts.append(f"ExportedImgs:{len(state.generated_images)}")

    parts.append(f"User:{prompt.strip()}")
    return "\n".join(parts)


def _strip_thinking(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    if "<think>" in text and "</think>" not in text:
        text = text.split("<think>", 1)[0]
    return text.strip()


def _has_tool_key(obj: dict[str, Any]) -> bool:
    return any(k in obj for k in ("tool", "action", "name"))


def _extract_json_actions(raw: str) -> list[dict[str, Any]]:
    cleaned = _strip_thinking(raw)
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned.strip(), flags=re.MULTILINE)

    for candidate in (cleaned,):
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, list):
                return [x for x in parsed if isinstance(x, dict) and _has_tool_key(x)]
            if isinstance(parsed, dict):
                if isinstance(parsed.get("actions"), list):
                    return [x for x in parsed["actions"] if isinstance(x, dict) and _has_tool_key(x)]
                if _has_tool_key(parsed):
                    return [parsed]
        except Exception:
            pass

    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start != -1 and end > start:
        sub = cleaned[start : end + 1]
        for attempt_sub in (sub, sub.replace("}]", "}}]")):
            try:
                parsed = json.loads(attempt_sub)
                if isinstance(parsed, list):
                    return [x for x in parsed if isinstance(x, dict) and _has_tool_key(x)]
            except Exception:
                pass

    recovered: list[dict[str, Any]] = []
    decoder = json.JSONDecoder()
    idx = 0
    while idx < len(cleaned):
        brace = cleaned.find("{", idx)
        if brace == -1:
            break
        try:
            obj, next_idx = decoder.raw_decode(cleaned, brace)
            if isinstance(obj, dict) and _has_tool_key(obj):
                recovered.append(obj)
            idx = next_idx
        except json.JSONDecodeError:
            tail_end = cleaned.find("]", brace)
            snippet = cleaned[brace:tail_end] if tail_end != -1 else cleaned[brace:]
            if snippet.count("{") == snippet.count("}") + 1:
                try:
                    obj = json.loads(snippet + "}")
                    if isinstance(obj, dict) and _has_tool_key(obj):
                        recovered.append(obj)
                        idx = tail_end if tail_end != -1 else len(cleaned)
                        continue
                except Exception:
                    pass
            idx = brace + 1
    return recovered


def _exec_search_pdf(
    pdf_path: Path | None, password: str | None, query: str
) -> str:
    if not pdf_path or not pdf_path.exists():
        return "No PDF is currently loaded."
    q = re.sub(r"[\"'`]+", "", (query or "").strip()).lower()
    if not q:
        return "Empty search query."

    try:
        doc = pdf_ops.open_pdf_with_password(pdf_path, password)
    except Exception as exc:
        return f"Could not read PDF: {exc}"

    hits: list[str] = []
    q_terms = [t for t in re.findall(r"[a-z0-9]+", q) if len(t) >= 2]
    try:
        for idx, page in enumerate(doc, 1):
            for ln in (page.get_text("text") or "").splitlines():
                clean_ln = " ".join(ln.split())
                if not clean_ln:
                    continue
                norm_ln = re.sub(r"[\"'`]+", "", clean_ln).lower()
                if q in norm_ln or (q_terms and all(t in norm_ln for t in q_terms)):
                    hits.append(f"p{idx}: {clean_ln[:110]}")
                    if len(hits) >= 8:
                        break
            if len(hits) >= 8:
                break
        if not hits:
            return f"No matches for '{query}' in {len(doc)}-page PDF."
        return "\n".join(hits)
    finally:
        doc.close()


def _exec_read_page(
    pdf_path: Path | None, password: str | None, page_num: int, max_chars: int = 1200
) -> str:
    if not pdf_path or not pdf_path.exists():
        return "No PDF is currently loaded."
    try:
        doc = pdf_ops.open_pdf_with_password(pdf_path, password)
    except Exception as exc:
        return f"Could not read PDF: {exc}"
    try:
        p = max(1, min(len(doc), int(page_num or 1)))
        text = " ".join((doc[p - 1].get_text("text") or "").split())
        if len(text) > max_chars:
            text = text[:max_chars] + "..."
        return f"Page {p}/{len(doc)}: {text or '(blank or scanned image page)'}"
    finally:
        doc.close()


def _exec_search_tools(query: str, state: SessionState) -> tuple[str, list[str]]:
    office_exts = {Path(d.filename).suffix.lower() for d in state.uploaded_docs}
    specs = RETRIEVER.retrieve(
        query,
        top_k=4,
        has_extra_pdfs=bool(state.uploaded_pdfs),
        has_images=bool(state.uploaded_images or state.generated_images),
        has_office_exts=office_exts,
    )
    lines = [f"- {s.name}:{s.schema} ({s.rule})" for s in specs]
    return "Discovered tools:\n" + "\n".join(lines), [s.name for s in specs]


def _canonicalize_raw_actions(raw_actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in raw_actions:
        raw_tool = str(
            item.get("tool") or item.get("action") or item.get("name") or ""
        ).strip().lower()
        params = item.get("params") or item.get("arguments") or {}
        if isinstance(params, str):
            try:
                params = json.loads(params)
            except Exception:
                params = {}
        if not isinstance(params, dict):
            params = {}

        if raw_tool in INSPECT_TOOLS:
            out.append({"tool": raw_tool, "params": params})
            continue

        canonical = ALIAS_MAP.get(raw_tool)
        if not canonical:
            continue
        if raw_tool == "pdf_to_images":
            fmt = str(params.get("format", "png")).lower()
            canonical = "pdf_to_jpg" if fmt in ("jpg", "jpeg") else "pdf_to_png"
        out.append({"tool": canonical, "params": params})
    return out


def _reflexion_validate(
    actions: list[dict[str, Any]],
    state: SessionState,
    pdf_path: Path | None,
    password: str | None,
) -> str | None:
    """
    Pure structural & environment-grounded Reflexion check (no NLP regexes):
    Verifies arguments against actual PDF state and returns an observation string on error.
    """
    total_pages = state.document.page_count if state.document else 0

    for act in actions:
        tool = act["tool"]
        params = act.get("params") or {}

        if tool == "remove_pages" and total_pages > 0:
            try:
                parsed = pdf_ops.parse_page_spec(params.get("pages"), total_pages)
            except ValueError as exc:
                return f"Validation error in remove_pages: {exc}"
            if len(parsed) >= total_pages:
                return (
                    f"Validation error: remove_pages({parsed}) would delete all {total_pages} pages. "
                    "At least 1 page must remain; use extract_pages if you want to keep specific pages."
                )

        if tool == "extract_pages" and total_pages > 0:
            try:
                pdf_ops.parse_page_spec(params.get("pages"), total_pages)
            except ValueError as exc:
                return f"Validation error in extract_pages: {exc}"

        if tool == "edit_pdf" and params.get("find_text") and pdf_path and pdf_path.exists():
            needle = str(params["find_text"])
            try:
                doc = pdf_ops.open_pdf_with_password(pdf_path, password)
                try:
                    found = any(p.search_for(needle) for p in doc)
                finally:
                    doc.close()
                if not found:
                    return (
                        f"Observation: find_text {needle!r} was NOT found in the PDF. "
                        "Call read_page(1) or search_pdf to see the exact text before calling edit_pdf."
                    )
            except Exception:
                pass

    return None


def _normalize_actions(
    raw_actions: list[dict[str, Any]], state: SessionState, user_prompt: str = ""
) -> list[PlannedAction]:
    planned: list[PlannedAction] = []
    sim_pages = state.document.page_count if state.document else 0

    for item in _canonicalize_raw_actions(raw_actions):
        tool = str(item.get("tool") or "").strip().lower()
        if tool not in TOOL_BY_NAME:
            continue
        params = dict(item.get("params") or {})
        action_id = f"act_{uuid.uuid4().hex[:8]}"
        summary = tool.replace("_", " ").capitalize()
        impact = ""

        if tool == "extract_pages":
            raw_pages = params.get("pages", [])
            parsed = (
                pdf_ops.parse_page_spec(raw_pages, sim_pages)
                if sim_pages > 0
                else ([int(p) for p in raw_pages] if isinstance(raw_pages, list) else [])
            )
            params = {"pages": parsed}
            if not parsed:
                continue
            after = len(parsed)
            summary = f"Extract/keep only page(s) {', '.join(map(str, parsed))}"
            impact = f"{sim_pages} -> {after} page(s)" if sim_pages else f"{after} page(s)"
            sim_pages = after

        elif tool == "remove_pages":
            raw_pages = params.get("pages", [])
            parsed = (
                pdf_ops.parse_page_spec(raw_pages, sim_pages)
                if sim_pages > 0
                else ([int(p) for p in raw_pages] if isinstance(raw_pages, list) else [])
            )
            params = {"pages": parsed}
            if not parsed or (sim_pages > 0 and len(parsed) >= sim_pages):
                continue
            after = max(1, sim_pages - len(parsed)) if sim_pages else 0
            summary = f"Remove page(s) {', '.join(map(str, parsed))}"
            impact = f"{sim_pages} -> {after} pages" if sim_pages else f"-{len(parsed)} page(s)"
            sim_pages = after

        elif tool == "merge_pdfs":
            summary = "Merge all uploaded PDFs"
            impact = f"{1 + len(state.uploaded_pdfs)} file(s)" if state.document else f"{len(state.uploaded_pdfs)} file(s)"

        elif tool == "split_pdf":
            mode = str(params.get("mode", "each_page"))
            every_n = int(params.get("every_n") or 1)
            ranges = params.get("ranges")
            params = {"mode": mode, "every_n": every_n, "ranges": ranges}
            summary = "Split PDF into separate files"
            impact = f"ranges: {ranges}" if ranges else (f"every {every_n} page(s)" if every_n > 1 else "1 page per file")

        elif tool == "organize_pdf":
            order = [int(x) for x in (params.get("order") or []) if str(x).isdigit()]
            params = {"order": order}
            summary = f"Reorder pages to {order}"
            impact = f"{len(order)} page(s)"

        elif tool == "rotate_pdf":
            angle = int(params.get("angle") or 90)
            pages = params.get("pages", "all")
            params = {"angle": angle, "pages": pages}
            summary = f"Rotate pages ({pages}) by {angle}°"

        elif tool == "add_pages":
            pages = params.get("pages", "all")
            insert_at = params.get("insert_at")
            params = {"pages": pages, "insert_at": insert_at}
            summary = f"Insert extra PDF pages ({pages})"
            impact = f"at page {insert_at}" if insert_at else "at end"

        elif tool == "reverse_pages":
            params = {}
            summary = "Reverse page order"
            impact = f"{sim_pages} pages" if sim_pages else ""

        elif tool == "duplicate_pages":
            pages = params.get("pages", [1])
            copies = max(1, int(params.get("copies") or 1))
            params = {"pages": pages, "copies": copies}
            summary = f"Duplicate page(s) {pages} (×{copies})"

        elif tool == "compress_pdf":
            preset = str(params.get("preset", "balanced")).lower().replace(" ", "_")
            if preset not in pdf_ops.COMPRESSION_PRESETS:
                preset = "balanced"
            base_dpi, base_q, _ = pdf_ops.COMPRESSION_PRESETS[preset]
            has_dpi = bool(re.search(r"\bdpi\b", user_prompt, re.I))
            has_q = bool(re.search(r"\bquality\b|%", user_prompt, re.I))
            dpi = int(params["dpi"]) if (has_dpi and params.get("dpi")) else base_dpi
            quality = int(params["quality"]) if (has_q and params.get("quality")) else base_q
            params = {"preset": preset, "dpi": max(48, min(300, dpi)), "quality": max(15, min(95, quality))}
            summary = f"Compress PDF ({preset.replace('_', ' ')})"
            impact = f"{params['dpi']} DPI · {params['quality']}% JPEG"

        elif tool == "repair_pdf":
            params = {}
            summary = "Repair corrupted PDF structure"

        elif tool == "ocr_pdf":
            force = bool(params.get("force", False))
            dpi = int(params.get("dpi") or 200)
            params = {"force": force, "dpi": dpi}
            summary = "Run OCR to make PDF searchable"
            impact = f"{dpi} DPI"

        elif tool == "flatten_pdf":
            params = {}
            summary = "Flatten forms and annotations"

        elif tool == "remove_blank_pages":
            threshold = float(params.get("threshold") or 0.995)
            params = {"threshold": threshold}
            summary = "Detect and remove blank pages"

        elif tool == "pdf_to_grayscale":
            dpi = int(params.get("dpi") or 150)
            params = {"dpi": dpi}
            summary = "Convert PDF to grayscale"

        elif tool in ("pdf_to_jpg", "pdf_to_png"):
            fmt = "jpeg" if tool == "pdf_to_jpg" else "png"
            pages = params.get("pages", "all")
            dpi = int(params.get("dpi") or 150)
            quality = int(params.get("quality") or 88)
            params = {"format": fmt, "pages": pages, "dpi": max(72, min(300, dpi)), "quality": max(10, min(100, quality))}
            pdesc = f"pages {', '.join(map(str, pages))}" if isinstance(pages, list) else ("all pages" if str(pages).lower() == "all" else f"pages {pages}")
            summary = f"Export {pdesc} to {fmt.upper()}"
            impact = f"{params['dpi']} DPI"

        elif tool in ("pdf_to_word", "pdf_to_excel", "pdf_to_powerpoint", "pdf_to_html", "pdf_to_text", "pdf_to_markdown"):
            label = tool.replace("pdf_to_", "").upper()
            params = {}
            summary = f"Convert PDF to {label}"

        elif tool == "pdf_to_pdfa":
            lvl = int(params.get("level") or 2)
            params = {"level": lvl}
            summary = f"Convert to archival PDF/A-{lvl}b"

        elif tool in ("word_to_pdf", "excel_to_pdf", "powerpoint_to_pdf"):
            label = tool.replace("_to_pdf", "").capitalize()
            summary = f"Convert {label} file to PDF"

        elif tool in ("images_to_pdf", "scan_to_pdf"):
            source = str(params.get("source", "all")).lower()
            page_size = str(params.get("page_size", "A4" if tool == "scan_to_pdf" else "fit"))
            if page_size.lower() == "a4":
                page_size = "A4"
            elif page_size.lower() == "letter":
                page_size = "Letter"
            else:
                page_size = "fit"
            params = {"source": source, "page_size": page_size, "orientation": str(params.get("orientation", "auto"))}
            summary = f"{'Scan & enhance' if tool == 'scan_to_pdf' else 'Combine'} {source} images into PDF"
            impact = f"Page size: {page_size}"

        elif tool == "html_to_pdf":
            summary = "Convert HTML to PDF"

        elif tool == "edit_pdf":
            summary = (
                f"Replace “{params.get('find_text')}” -> “{params.get('replace_text')}”"
                if params.get("find_text")
                else f"Insert text on page {params.get('page', 1)}"
            )

        elif tool == "add_page_numbers":
            pos = str(params.get("position", "bottom-center"))
            params = {
                "position": pos,
                "start_number": int(params.get("start_number") or 1),
                "format": str(params.get("format") or "Page {n} of {total}"),
                "pages": params.get("pages", "all"),
            }
            summary = f"Add page numbers ({pos})"

        elif tool == "add_watermark":
            txt = str(params.get("text") or "CONFIDENTIAL")
            params = {
                "text": txt,
                "opacity": float(params.get("opacity") or 0.22),
                "angle": float(params.get("angle") or 45.0),
                "color": str(params.get("color") or "gray"),
                "pages": params.get("pages", "all"),
            }
            summary = f"Add watermark “{txt}”"

        elif tool == "crop_pdf":
            margin = float(params.get("margin_mm") or 12.0)
            params = {"margin_mm": margin, "pages": params.get("pages", "all")}
            summary = f"Crop {margin}mm margins"

        elif tool == "add_header_footer":
            summary = "Add custom header/footer"

        elif tool == "sign_pdf":
            signer = str(params.get("signer_name") or "Signed")
            params = {"signer_name": signer, "page": int(params.get("page") or -1), "position": str(params.get("position") or "bottom-right")}
            summary = f"Add visual signature ({signer})"

        elif tool == "stamp_pdf":
            lbl = str(params.get("label") or "APPROVED").upper()
            params = {"label": lbl, "color": str(params.get("color") or "red"), "position": str(params.get("position") or "top-right"), "pages": params.get("pages", "all")}
            summary = f"Add stamp “{lbl}”"

        elif tool == "highlight_pdf":
            q = str(params.get("text") or "")
            params = {"text": q, "color": str(params.get("color") or "yellow"), "pages": params.get("pages", "all")}
            summary = f"Highlight “{q}”"

        elif tool == "redact_pdf":
            summary = "Permanently redact sensitive content"
            impact = f"terms={params.get('terms') or []} patterns={params.get('patterns') or []}"

        elif tool == "protect_pdf":
            pw = str(params.get("user_password") or params.get("password") or "")
            params = {"user_password": pw, "allow_print": bool(params.get("allow_print", True)), "allow_copy": bool(params.get("allow_copy", False))}
            summary = "Password-protect PDF (AES-256)"

        elif tool == "unlock_pdf":
            pw = str(params.get("password") or "")
            params = {"password": pw}
            summary = "Unlock / decrypt PDF"

        elif tool == "digital_sign_pdf":
            signer = str(params.get("signer_name") or "Folio User")
            params = {"signer_name": signer, "reason": str(params.get("reason") or "Document approval")}
            summary = f"Digitally sign PDF ({signer})"

        elif tool == "metadata_editor":
            summary = "Strip PDF metadata" if params.get("strip_all") else "Edit PDF metadata"

        elif tool == "security_check":
            params = {}
            summary = "Run PDF security inspection"

        planned.append(
            PlannedAction(
                action_id=action_id,
                tool=tool,
                params=params,
                summary=summary,
                estimated_impact=impact,
            )
        )
    return planned


def _build_assistant_reply(actions: list[PlannedAction], auto_apply: bool) -> str:
    if not actions:
        return (
            "I couldn't map that request to any of the PDF tools. "
            "Open the Prompt Guide to see examples across Organize, Optimize, Convert, Edit, and Security."
        )
    verb = "Applying" if auto_apply else "Planned"
    lines = [f"{verb} {len(actions)} action(s):"]
    for idx, act in enumerate(actions, 1):
        detail = f" ({act.estimated_impact})" if act.estimated_impact else ""
        lines.append(f"{idx}. {act.summary}{detail}")
    return "\n".join(lines)


async def check_model_health() -> dict[str, Any]:
    models_url = LLM_BASE_URL.rsplit("/v1/", 1)[0] + "/v1/models"
    try:
        async with httpx.AsyncClient(http2=False, timeout=8.0) as client:
            r = await client.get(
                models_url, headers={"Authorization": f"Bearer {LLM_API_KEY}"}
            )
            if r.status_code == 200:
                return {"online": True, "model": LLM_MODEL, "endpoint": LLM_BASE_URL}
            return {"online": False, "model": LLM_MODEL, "status": r.status_code}
    except Exception as exc:
        return {"online": False, "model": LLM_MODEL, "error": str(exc)}


async def _stream_llm_turn(
    messages: list[dict[str, str]],
) -> AsyncGenerator[dict[str, Any], None]:
    headers = {
        "Authorization": f"Bearer {LLM_API_KEY}",
        "Content-Type": "application/json",
    }
    collected = ""
    attempts = 0
    max_attempts = 4
    transient_retries = 0
    finished_cleanly = False

    while attempts < max_attempts and not finished_cleanly:
        attempts += 1
        attempt_t0 = asyncio.get_running_loop().time()
        turn_messages = list(messages)
        if attempts > 1 and collected:
            already = _extract_json_actions(collected)
            done_desc = ", ".join(
                str(a.get("tool") or a.get("action") or "") for a in already
            ) if already else "none"
            turn_messages = list(messages[:-1]) + [
                {
                    "role": "user",
                    "content": f"{messages[-1]['content']}\nAlready parsed: [{done_desc}]. Output remaining JSON array only:",
                }
            ]

        payload = {
            "model": LLM_MODEL,
            "stream": True,
            "temperature": 0.0,
            "max_tokens": 180,
            "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": turn_messages,
        }

        chunk_buf = ""
        try:
            async with httpx.AsyncClient(
                http2=False, timeout=httpx.Timeout(LLM_TIMEOUT_SECONDS, connect=15.0)
            ) as client:
                async with client.stream(
                    "POST", LLM_BASE_URL, headers=headers, json=payload
                ) as resp:
                    if resp.status_code >= 400:
                        body = await resp.aread()
                        raise RuntimeError(
                            f"Model endpoint returned HTTP {resp.status_code}: {body.decode('utf-8', 'ignore')[:200]}"
                        )
                    async for line in resp.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        data_str = line[6:].strip()
                        if data_str == "[DONE]":
                            finished_cleanly = True
                            break
                        try:
                            chunk = json.loads(data_str)
                        except Exception:
                            continue
                        choice = (chunk.get("choices") or [{}])[0]
                        delta = choice.get("delta") or {}
                        tok = delta.get("content") or ""
                        if tok:
                            chunk_buf += tok
                            yield {"type": "token", "token": tok}
                        if choice.get("finish_reason"):
                            finished_cleanly = True
        except (httpx.RemoteProtocolError, httpx.ReadTimeout, httpx.ConnectError) as exc:
            elapsed_attempt = asyncio.get_running_loop().time() - attempt_t0
            if chunk_buf:
                collected = collected + "\n" + chunk_buf if collected else chunk_buf
            elif elapsed_attempt < 4.0 and transient_retries < 2:
                transient_retries += 1
                attempts -= 1
            if attempts >= max_attempts and not collected:
                yield {
                    "type": "turn_done",
                    "raw": collected,
                    "calls": [],
                    "error": f"Model connection interrupted ({exc}). Please retry.",
                }
                return
            yield {
                "type": "status",
                "message": "Connection reset by upstream proxy; resuming…",
            }
            continue
        except Exception as exc:
            yield {"type": "turn_done", "raw": collected, "calls": [], "error": str(exc)}
            return

        if chunk_buf:
            collected = collected + "\n" + chunk_buf if collected else chunk_buf

    yield {
        "type": "turn_done",
        "raw": collected,
        "calls": _extract_json_actions(collected),
        "error": None,
    }


async def stream_plan_actions(
    prompt: str,
    state: SessionState,
    auto_apply: bool = False,
    pdf_path: Path | None = None,
    password: str | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """
    Zero-Regex ReAct + Reflexion Agent Loop:
    1. Hybrid ONNX Dense + BM25 RRF retrieves Top-K candidate tools.
    2. Multi-turn ReAct loop on unoq-node-01 lets the LLM inspect PDF pages/text/tools itself.
    3. Reflexion validation checks structural invariants & feeds errors back for self-correction.
    """
    office_exts = {Path(d.filename).suffix.lower() for d in state.uploaded_docs}
    retrieved = RETRIEVER.retrieve(
        prompt,
        top_k=5,
        has_extra_pdfs=bool(state.uploaded_pdfs),
        has_images=bool(state.uploaded_images or state.generated_images),
        has_office_exts=office_exts,
    )
    retrieved_names = [t.name for t in retrieved]
    yield {
        "type": "status",
        "message": f"ONNX+BM25 retrieved {len(retrieved)}/{len(TOOL_CATALOG)} tools: {', '.join(retrieved_names)}",
        "retrieved_tools": retrieved_names,
    }

    system_prompt = build_react_system_prompt(retrieved, has_pdf=bool(state.document))
    user_content = build_user_context(prompt, state)
    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_content},
    ]

    max_react_turns = 5
    raw_trace: list[str] = []
    final_actions: list[dict[str, Any]] = []

    for turn in range(1, max_react_turns + 1):
        yield {
            "type": "status",
            "message": f"ReAct turn {turn}/{max_react_turns} · Reasoning on {LLM_MODEL}…",
        }

        turn_raw = ""
        turn_calls: list[dict[str, Any]] = []
        turn_err: str | None = None

        async for evt in _stream_llm_turn(messages):
            if evt["type"] == "turn_done":
                turn_raw = evt["raw"]
                turn_calls = evt["calls"]
                turn_err = evt["error"]
            else:
                yield evt

        if turn_raw:
            raw_trace.append(turn_raw)
        if turn_err and not turn_calls:
            yield {"type": "error", "message": turn_err}
            return

        canonical = _canonicalize_raw_actions(turn_calls)
        inspect_calls = [c for c in canonical if c["tool"] in INSPECT_TOOLS]
        action_calls = [c for c in canonical if c["tool"] not in INSPECT_TOOLS]

        if inspect_calls:
            obs_blocks: list[str] = []
            for call in inspect_calls:
                cname = call["tool"]
                cparams = call["params"]
                if cname == "search_pdf":
                    q = str(cparams.get("query") or "")
                    yield {"type": "status", "message": f"ReAct · search_pdf({q!r})"}
                    obs_blocks.append(f"search_pdf({q!r}):\n{_exec_search_pdf(pdf_path, password, q)}")
                elif cname == "read_page":
                    p = int(cparams.get("page") or 1)
                    yield {"type": "status", "message": f"ReAct · read_page({p})"}
                    obs_blocks.append(_exec_read_page(pdf_path, password, p))
                elif cname == "search_tools":
                    q = str(cparams.get("query") or "")
                    yield {"type": "status", "message": f"ReAct · search_tools({q!r})"}
                    obs, found_names = _exec_search_tools(q, state)
                    for fn in found_names:
                        if fn not in retrieved_names:
                            retrieved_names.append(fn)
                    obs_blocks.append(obs)

            messages.append({"role": "assistant", "content": turn_raw})
            messages.append(
                {
                    "role": "user",
                    "content": "Observation:\n"
                    + "\n".join(obs_blocks)
                    + "\nOutput JSON array of final action tools (or next inspect tool):",
                }
            )
            continue

        if action_calls:
            reflexion_msg = _reflexion_validate(action_calls, state, pdf_path, password)
            if reflexion_msg and turn < max_react_turns:
                yield {
                    "type": "status",
                    "message": f"Reflexion · {reflexion_msg[:90]}",
                }
                messages.append({"role": "assistant", "content": turn_raw})
                messages.append(
                    {
                        "role": "user",
                        "content": f"{reflexion_msg}\nFix and output corrected JSON array:",
                    }
                )
                continue

            ordered = order_actions_by_dependencies(action_calls)
            before_seq = [a["tool"] for a in action_calls]
            after_seq = [a["tool"] for a in ordered]
            if len(after_seq) > 1 and before_seq != after_seq:
                yield {
                    "type": "status",
                    "message": f"Ordered pipeline: {' -> '.join(after_seq)}",
                }
            final_actions = ordered
            break

        # Neither inspect nor action call parsed cleanly -> ask Reflexion retry once
        if turn < max_react_turns:
            messages.append({"role": "assistant", "content": turn_raw or "[]"})
            messages.append(
                {
                    "role": "user",
                    "content": "Output a valid JSON array of tool calls from the list above.",
                }
            )

    planned = _normalize_actions(final_actions, state, user_prompt=prompt)
    reply = _build_assistant_reply(planned, auto_apply)

    yield {
        "type": "plan",
        "actions": [a.model_dump() for a in planned],
        "reply": reply,
        "raw": "\n".join(raw_trace),
        "retrieved_tools": retrieved_names,
    }
