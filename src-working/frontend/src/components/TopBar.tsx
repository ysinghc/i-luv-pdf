import { Download, FileUp, ImagePlus, Moon, Sun, Terminal } from "lucide-react";
import type { DocumentInfo, HealthStatus } from "../types";
import { formatBytes, savingsPercent } from "../utils/format";

interface TopBarProps {
  sessionId: string;
  document: DocumentInfo | null;
  health: HealthStatus | null;
  isBusy: boolean;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  onPickPdf: () => void;
  onPickImages: () => void;
}

export function TopBar({
  sessionId,
  document: doc,
  health,
  isBusy,
  theme,
  onToggleTheme,
  onPickPdf,
  onPickImages,
}: TopBarProps) {
  const savedPct = doc ? savingsPercent(doc.original_size_bytes, doc.size_bytes) : 0;
  const modelOnline = health?.llm?.online ?? false;
  const modelName = health?.llm?.model || "qwen3.5-2b";

  return (
    <header className="topbar">
      <div className="topbar-left">
        <div className="brand">
          <span className="brand-icon" aria-hidden="true">
            <Terminal size={16} strokeWidth={2.2} />
          </span>
          <h1 className="brand-title">Folio</h1>
          {sessionId ? (
            <span className="session-tag mono" title="Active workspace session ID">
              {sessionId}
            </span>
          ) : null}
        </div>

        <div className="doc-status" aria-live="polite">
          {doc ? (
            <>
              <span className="doc-name" title={doc.filename}>
                {doc.filename}
              </span>
              <span className="doc-meta mono">
                {doc.page_count}p · {formatBytes(doc.size_bytes)}
              </span>
              {savedPct > 0 ? (
                <span className="savings-pill mono">-{savedPct}%</span>
              ) : null}
            </>
          ) : (
            <span className="doc-empty">No PDF loaded</span>
          )}
        </div>
      </div>

      <div className="topbar-right">
        <div
          className="model-badge"
          title={
            modelOnline
              ? `Connected to ${modelName}`
              : health
              ? `Model unreachable (${health.llm.error || health.llm.status || "offline"})`
              : "Checking model status…"
          }
        >
          <span
            className={`status-led ${
              isBusy ? "is-busy" : modelOnline ? "is-online" : "is-offline"
            }`}
            aria-hidden="true"
          />
          <span className="mono">{modelName}</span>
          <span className="model-state">
            {isBusy ? "Running" : modelOnline ? "Ready" : health ? "Offline" : "Checking"}
          </span>
        </div>

        <button
          type="button"
          className="btn btn-icon"
          onClick={onToggleTheme}
          aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
          title={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
        >
          {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
        </button>

        <button type="button" className="btn btn-secondary" onClick={onPickPdf}>
          <FileUp size={15} />
          <span>Upload PDF</span>
        </button>

        <button type="button" className="btn btn-secondary" onClick={onPickImages}>
          <ImagePlus size={15} />
          <span>Add files</span>
        </button>

        {doc?.download_url ? (
          <a
            className="btn btn-primary"
            href={doc.download_url}
            download={doc.filename}
          >
            <Download size={15} />
            <span>Download PDF</span>
          </a>
        ) : null}
      </div>
    </header>
  );
}
