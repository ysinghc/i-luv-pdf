from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class PlannedAction(BaseModel):
    action_id: str
    tool: str
    params: dict[str, Any] = Field(default_factory=dict)
    summary: str
    estimated_impact: str = ""


class OutputArtifact(BaseModel):
    artifact_id: str
    kind: Literal["pdf", "image", "zip", "doc", "report"]
    filename: str
    mime_type: str
    size_bytes: int
    width: int | None = None
    height: int | None = None
    page_number: int | None = None
    source_op_id: str | None = None
    url: str
    download_url: str


class AuditEntry(BaseModel):
    op_id: str
    seq: int
    created_at: str
    prompt: str = ""
    tool: str
    params: dict[str, Any] = Field(default_factory=dict)
    resolved_params: dict[str, Any] = Field(default_factory=dict)
    status: Literal["active", "reverted", "conflict"] = "active"
    status_reason: str = ""
    summary: str
    details: str = ""
    pages_before: int = 0
    pages_after: int = 0
    size_before: int = 0
    size_after: int = 0
    artifacts: list[OutputArtifact] = Field(default_factory=list)


class PagePreview(BaseModel):
    page_number: int
    orig_page_number: int | None = None
    width_pt: float
    height_pt: float
    text_snippet: str = ""
    thumbnail_url: str


class DocumentInfo(BaseModel):
    filename: str
    page_count: int
    size_bytes: int
    original_filename: str
    original_page_count: int
    original_size_bytes: int
    pages: list[PagePreview] = Field(default_factory=list)
    download_url: str | None = None
    pdf_url: str | None = None


class SessionState(BaseModel):
    session_id: str
    document: DocumentInfo | None = None
    uploaded_images: list[OutputArtifact] = Field(default_factory=list)
    uploaded_pdfs: list[OutputArtifact] = Field(default_factory=list)
    uploaded_docs: list[OutputArtifact] = Field(default_factory=list)
    generated_images: list[OutputArtifact] = Field(default_factory=list)
    generated_files: list[OutputArtifact] = Field(default_factory=list)
    generated_zips: list[OutputArtifact] = Field(default_factory=list)
    audit_trail: list[AuditEntry] = Field(default_factory=list)
    pending_plan: list[PlannedAction] = Field(default_factory=list)
    last_message: str = ""


class ChatRequest(BaseModel):
    prompt: str
    auto_apply: bool = False


class ExecutePlanRequest(BaseModel):
    actions: list[PlannedAction]
    prompt: str = ""


class ToggleOperationRequest(BaseModel):
    action: Literal["revert", "reapply"]
