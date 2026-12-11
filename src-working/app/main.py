from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.config import FRONTEND_DIST_DIR, STATIC_DIR
from app.models import (
    ChatRequest,
    ExecutePlanRequest,
    PlannedAction,
    SessionState,
    ToggleOperationRequest,
)
from app.session_store import SessionManager
from app.tool_registry import TOOL_CATALOG
from app import llm_agent

app = FastAPI(title="Folio — AI PDF Workbench", version="1.0.0")
if (FRONTEND_DIST_DIR / "assets").exists():
    app.mount(
        "/assets",
        StaticFiles(directory=str(FRONTEND_DIST_DIR / "assets")),
        name="frontend-assets",
    )
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
logger = logging.getLogger("uvicorn.error")

store = SessionManager()


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    dist_index = FRONTEND_DIST_DIR / "index.html"
    index_path = dist_index if dist_index.exists() else (STATIC_DIR / "index.html")
    html = index_path.read_text(encoding="utf-8")
    return HTMLResponse(content=html, headers={"Cache-Control": "no-cache"})


@app.get("/api/health")
async def health() -> dict:
    model_status = await llm_agent.check_model_health()
    return {"ok": True, "llm": model_status, "tool_count": len(TOOL_CATALOG)}


@app.get("/api/tools")
async def list_tools() -> dict:
    return {
        "count": len(TOOL_CATALOG),
        "tools": [
            {
                "name": t.name,
                "category": t.category,
                "rule": t.rule,
                "schema": t.schema,
                "example": t.examples[0] if t.examples else "",
            }
            for t in TOOL_CATALOG
        ],
    }


@app.post("/api/sessions", response_model=SessionState)
async def create_session() -> SessionState:
    return store.create_session()


@app.get("/api/sessions/{session_id}", response_model=SessionState)
async def get_session(session_id: str) -> SessionState:
    try:
        return store.get_state(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/upload-pdf", response_model=SessionState)
async def upload_pdf(
    session_id: str, file: UploadFile = File(...)
) -> SessionState:
    data = await file.read()
    if not data or not data.lstrip().startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Please upload a valid PDF file.")
    try:
        return store.upload_pdf(session_id, file.filename or "document.pdf", data)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not read PDF: {exc}") from exc


@app.post("/api/sessions/{session_id}/upload-images", response_model=SessionState)
async def upload_images(
    session_id: str, files: list[UploadFile] = File(...)
) -> SessionState:
    if not files:
        raise HTTPException(status_code=400, detail="No image files provided.")
    payload: list[tuple[str, bytes]] = []
    for f in files:
        data = await f.read()
        if data:
            payload.append((f.filename or "image.png", data))
    if not payload:
        raise HTTPException(status_code=400, detail="Uploaded images are empty.")
    try:
        return store.upload_images(session_id, payload)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid image file: {exc}") from exc


@app.post("/api/sessions/{session_id}/upload-files", response_model=SessionState)
async def upload_extra_files(
    session_id: str, files: list[UploadFile] = File(...)
) -> SessionState:
    if not files:
        raise HTTPException(status_code=400, detail="No files provided.")
    payload: list[tuple[str, bytes]] = []
    for f in files:
        data = await f.read()
        if data:
            payload.append((f.filename or "file.bin", data))
    if not payload:
        raise HTTPException(status_code=400, detail="Uploaded files are empty.")
    try:
        return store.upload_extra_files(session_id, payload)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/chat")
async def chat_plan(session_id: str, req: ChatRequest) -> StreamingResponse:
    try:
        state = store.get_state(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    prompt = req.prompt.strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Prompt cannot be empty.")

    pdf_path, active_pw = store.get_active_pdf_context(session_id)

    async def event_stream():
        try:
            async for event in llm_agent.stream_plan_actions(
                prompt,
                state,
                auto_apply=req.auto_apply,
                pdf_path=pdf_path,
                password=active_pw,
            ):
                if event["type"] == "plan":
                    logger.info(
                        "LLM plan sid=%s prompt=%r raw=%r actions=%s",
                        session_id,
                        prompt,
                        event.get("raw", ""),
                        event["actions"],
                    )
                    store.log_llm_trace(
                        session_id,
                        {
                            "prompt": prompt,
                            "retrieved_tools": event.get("retrieved_tools", []),
                            "raw": event.get("raw", ""),
                            "actions": event["actions"],
                        },
                    )
                    actions = [PlannedAction(**a) for a in event["actions"]]
                    if req.auto_apply and actions:
                        yield f"data: {json.dumps({'type': 'status', 'message': 'Applying actions to document…'})}\n\n"
                        new_state = store.append_and_execute_plan(
                            session_id, actions, prompt=prompt
                        )
                        done_payload = {
                            "type": "executed",
                            "reply": event["reply"],
                            "state": new_state.model_dump(),
                        }
                        yield f"data: {json.dumps(done_payload)}\n\n"
                    else:
                        new_state = store.set_pending_plan(
                            session_id, actions, event["reply"]
                        )
                        done_payload = {
                            "type": "planned",
                            "reply": event["reply"],
                            "actions": event["actions"],
                            "state": new_state.model_dump(),
                        }
                        yield f"data: {json.dumps(done_payload)}\n\n"
                else:
                    yield f"data: {json.dumps(event)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/sessions/{session_id}/execute", response_model=SessionState)
async def execute_plan(session_id: str, req: ExecutePlanRequest) -> SessionState:
    if not req.actions:
        raise HTTPException(status_code=400, detail="No actions selected to execute.")
    try:
        return store.append_and_execute_plan(
            session_id, req.actions, prompt=req.prompt
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/dismiss-plan", response_model=SessionState)
async def dismiss_plan(session_id: str) -> SessionState:
    try:
        return store.clear_pending_plan(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/operations/{op_id}", response_model=SessionState)
async def toggle_operation(
    session_id: str, op_id: str, req: ToggleOperationRequest
) -> SessionState:
    try:
        return store.toggle_operation(session_id, op_id, req.action)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/reset", response_model=SessionState)
async def reset_session(session_id: str) -> SessionState:
    try:
        return store.reset_to_original(session_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/sessions/{session_id}/files/{rel_path:path}")
async def serve_session_file(
    session_id: str,
    rel_path: str,
    download: int = Query(0),
    name: str | None = Query(None),
) -> FileResponse:
    try:
        file_path = store.get_file_path(session_id, rel_path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    headers = {}
    if download:
        dl_name = Path(name).name if name else file_path.name
        headers["Content-Disposition"] = f'attachment; filename="{dl_name}"'
    return FileResponse(path=str(file_path), headers=headers)
