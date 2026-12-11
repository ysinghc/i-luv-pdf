export type ToolName = string;

export interface ToolCatalogItem {
  name: string;
  category: "organize" | "optimize" | "convert" | "edit" | "security";
  rule: string;
  schema: string;
  example: string;
}

export interface PlannedAction {
  action_id: string;
  tool: ToolName;
  params: Record<string, unknown>;
  summary: string;
  estimated_impact: string;
}

export interface OutputArtifact {
  artifact_id: string;
  kind: "pdf" | "image" | "zip" | "doc" | "report";
  filename: string;
  mime_type: string;
  size_bytes: number;
  width: number | null;
  height: number | null;
  page_number: number | null;
  source_op_id: string | null;
  url: string;
  download_url: string;
}

export interface AuditEntry {
  op_id: string;
  seq: number;
  created_at: string;
  prompt: string;
  tool: ToolName;
  params: Record<string, unknown>;
  resolved_params: Record<string, unknown>;
  status: "active" | "reverted" | "conflict";
  status_reason: string;
  summary: string;
  details: string;
  pages_before: number;
  pages_after: number;
  size_before: number;
  size_after: number;
  artifacts: OutputArtifact[];
}

export interface PagePreview {
  page_number: number;
  orig_page_number: number | null;
  width_pt: number;
  height_pt: number;
  text_snippet: string;
  thumbnail_url: string;
}

export interface DocumentInfo {
  filename: string;
  page_count: number;
  size_bytes: number;
  original_filename: string;
  original_page_count: number;
  original_size_bytes: number;
  pages: PagePreview[];
  download_url: string | null;
  pdf_url: string | null;
}

export interface SessionState {
  session_id: string;
  document: DocumentInfo | null;
  uploaded_images: OutputArtifact[];
  uploaded_pdfs: OutputArtifact[];
  uploaded_docs: OutputArtifact[];
  generated_images: OutputArtifact[];
  generated_files: OutputArtifact[];
  generated_zips: OutputArtifact[];
  audit_trail: AuditEntry[];
  pending_plan: PlannedAction[];
  last_message: string;
}

export interface HealthStatus {
  ok: boolean;
  tool_count?: number;
  llm: {
    online: boolean;
    model: string;
    endpoint?: string;
    status?: number;
    error?: string;
  };
}

export interface FeedMessage {
  id: string;
  role: "user" | "assistant" | "error" | "system";
  text: string;
  timestamp: string;
}

export interface ActivityProgress {
  active: boolean;
  phase: "connecting" | "streaming" | "executing" | "replaying" | "uploading";
  message: string;
  streamTokens: string;
  startedAt: number;
}
