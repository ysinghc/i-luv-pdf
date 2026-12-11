import { AlertTriangle, CheckCircle2, History, RotateCcw, Undo2 } from "lucide-react";
import type { AuditEntry, DocumentInfo } from "../types";
import { formatBytes, formatTime } from "../utils/format";

interface AuditTimelineProps {
  entries: AuditEntry[];
  document: DocumentInfo | null;
  isBusy: boolean;
  onToggleOperation: (opId: string, action: "revert" | "reapply") => void;
}

export function AuditTimeline({
  entries,
  document: doc,
  isBusy,
  onToggleOperation,
}: AuditTimelineProps) {
  const activeCount = entries.filter((e) => e.status === "active").length;
  const reversed = [...entries].reverse();

  return (
    <section className="audit-section" aria-labelledby="audit-heading">
      <div className="section-head">
        <div className="section-title-row">
          <History size={15} />
          <h3 id="audit-heading">Audit trail</h3>
        </div>
        <span className="mono section-meta">
          {activeCount} active / {entries.length} total
        </span>
      </div>

      {entries.length === 0 ? (
        <div className="audit-empty">
          Every action applied to your PDF appears here with exact before/after diffs
          and one-click per-step revert.
        </div>
      ) : (
        <ol className="audit-list">
          {reversed.map((op) => (
            <li key={op.op_id} className={`audit-card is-${op.status}`}>
              <div className="audit-card-top">
                <div className="audit-badges">
                  <span className="seq-tag mono">#{op.seq}</span>
                  <span className="tool-tag mono">{op.tool}</span>
                  <span className={`state-pill is-${op.status}`}>
                    {op.status === "active" ? (
                      <>
                        <CheckCircle2 size={12} />
                        <span>Applied</span>
                      </>
                    ) : op.status === "reverted" ? (
                      <>
                        <Undo2 size={12} />
                        <span>Reverted</span>
                      </>
                    ) : (
                      <>
                        <AlertTriangle size={12} />
                        <span>Conflict</span>
                      </>
                    )}
                  </span>
                </div>

                {op.status === "reverted" ? (
                  <button
                    type="button"
                    className="btn btn-reapply btn-sm"
                    disabled={isBusy}
                    aria-label={`Re-apply change ${op.seq}: ${op.summary}`}
                    onClick={() => onToggleOperation(op.op_id, "reapply")}
                  >
                    <RotateCcw size={13} />
                    <span>Re-apply</span>
                  </button>
                ) : (
                  <button
                    type="button"
                    className="btn btn-revert btn-sm"
                    disabled={isBusy}
                    aria-label={`Revert change ${op.seq}: ${op.summary}`}
                    onClick={() => onToggleOperation(op.op_id, "revert")}
                  >
                    <Undo2 size={13} />
                    <span>Revert</span>
                  </button>
                )}
              </div>

              <div className="audit-summary">{op.summary}</div>

              <div className="audit-metrics mono">
                <span>{op.details || op.tool}</span>
                {op.created_at ? <span>· {formatTime(op.created_at)}</span> : null}
              </div>

              {op.prompt ? (
                <div className="audit-prompt">Prompt: “{op.prompt}”</div>
              ) : null}

              <details className="audit-params-details">
                <summary className="mono">Parameters</summary>
                <pre className="mono">
                  <code>{JSON.stringify(op.params, null, 2)}</code>
                </pre>
              </details>
            </li>
          ))}

          {doc ? (
            <li className="audit-anchor">
              <span className="seq-tag mono">v0</span>
              <span className="audit-anchor-text">
                Original upload: <strong>{doc.original_filename}</strong>
              </span>
              <span className="mono audit-anchor-meta">
                {doc.original_page_count}p · {formatBytes(doc.original_size_bytes)}
              </span>
            </li>
          ) : null}
        </ol>
      )}
    </section>
  );
}
