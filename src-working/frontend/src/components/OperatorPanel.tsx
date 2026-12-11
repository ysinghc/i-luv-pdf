import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import {
  BookOpen,
  Play,
  RotateCcw,
  Send,
  Sparkles,
  Square,
  X,
} from "lucide-react";
import type {
  ActivityProgress,
  AuditEntry,
  DocumentInfo,
  FeedMessage,
  PlannedAction,
} from "../types";
import { AuditTimeline } from "./AuditTimeline";

const STARTER_PROMPTS = [
  {
    label: "Keep only last page",
    prompt: "I just want the last page of the document as the pdf",
  },
  {
    label: "Remove p.2 & compress",
    prompt: "Remove page 2 and compress with balanced quality",
  },
  {
    label: "Extreme compress",
    prompt: "Compress this PDF to smallest size",
  },
  {
    label: "Export PNGs",
    prompt: "Export all pages as PNG at 150 DPI",
  },
];

interface OperatorPanelProps {
  prompt: string;
  onChangePrompt: (value: string) => void;
  autoApply: boolean;
  onChangeAutoApply: (value: boolean) => void;
  activity: ActivityProgress;
  messages: FeedMessage[];
  pendingPlan: PlannedAction[];
  selectedActionIds: Set<string>;
  onToggleActionSelect: (actionId: string) => void;
  onApplyPlan: () => void;
  onDismissPlan: () => void;
  auditTrail: AuditEntry[];
  document: DocumentInfo | null;
  onSubmitPrompt: () => void;
  onCancelStream: () => void;
  onToggleOperation: (opId: string, action: "revert" | "reapply") => void;
  onOpenReset: () => void;
  onOpenGuide: () => void;
  promptInputRef: React.RefObject<HTMLTextAreaElement | null>;
}

export function OperatorPanel({
  prompt,
  onChangePrompt,
  autoApply,
  onChangeAutoApply,
  activity,
  messages,
  pendingPlan,
  selectedActionIds,
  onToggleActionSelect,
  onApplyPlan,
  onDismissPlan,
  auditTrail,
  document: doc,
  onSubmitPrompt,
  onCancelStream,
  onToggleOperation,
  onOpenReset,
  onOpenGuide,
  promptInputRef,
}: OperatorPanelProps) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const [elapsedSec, setElapsedSec] = useState(0);

  useEffect(() => {
    if (!activity.active) {
      setElapsedSec(0);
      return;
    }
    const id = window.setInterval(() => {
      setElapsedSec((performance.now() - activity.startedAt) / 1000);
    }, 100);
    return () => window.clearInterval(id);
  }, [activity.active, activity.startedAt]);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [messages.length, pendingPlan.length, activity.active]);

  const activeAuditCount = auditTrail.filter((a) => a.status === "active").length;
  const selectedCount = selectedActionIds.size;

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    onSubmitPrompt();
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      onSubmitPrompt();
    }
  }

  return (
    <aside className="console-pane" aria-labelledby="console-heading">
      <div className="pane-toolbar">
        <div className="section-title-row">
          <Sparkles size={15} />
          <h2 id="console-heading" className="console-title">
            AI operator
          </h2>
        </div>

        <div className="console-actions">
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={onOpenGuide}
          >
            <BookOpen size={14} />
            <span>Guide</span>
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            disabled={activeAuditCount === 0 || activity.active}
            onClick={onOpenReset}
          >
            <RotateCcw size={14} />
            <span>Reset all</span>
          </button>
        </div>
      </div>

      <div className="console-scroll" ref={scrollRef}>
        {/* Quick prompts */}
        <section aria-label="Quick prompt presets">
          <div className="chips-row">
            {STARTER_PROMPTS.map((item) => (
              <button
                key={item.label}
                type="button"
                className="chip-btn"
                onClick={() => {
                  onChangePrompt(item.prompt);
                  promptInputRef.current?.focus();
                }}
              >
                {item.label}
              </button>
            ))}
          </div>
        </section>

        {/* Live Telemetry / Activity Card */}
        {activity.active ? (
          <section className="telemetry-card" aria-live="polite">
            <div className="telemetry-top">
              <div className="telemetry-status">
                <span className="pulse-dot" aria-hidden="true" />
                <span>{activity.message}</span>
              </div>
              <div className="telemetry-right">
                <span className="mono elapsed-tag">{elapsedSec.toFixed(1)}s</span>
                {activity.phase === "connecting" || activity.phase === "streaming" ? (
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={onCancelStream}
                  >
                    <Square size={12} />
                    <span>Stop</span>
                  </button>
                ) : null}
              </div>
            </div>

            <progress aria-label="Operation progress" />

            {activity.streamTokens ? (
              <pre className="stream-preview mono">
                <code>{activity.streamTokens}</code>
              </pre>
            ) : null}
          </section>
        ) : null}

        {/* Message Feed */}
        {messages.length > 0 ? (
          <div className="message-feed" aria-live="polite">
            {messages.map((msg) => (
              <div key={msg.id} className={`msg-bubble is-${msg.role}`}>
                <div className="msg-text">{msg.text}</div>
                <span className="msg-time mono">{msg.timestamp}</span>
              </div>
            ))}
          </div>
        ) : null}

        {/* Proposed Action Plan Card */}
        {pendingPlan.length > 0 ? (
          <section className="plan-card" aria-labelledby="plan-heading">
            <div className="plan-head">
              <div>
                <h3 id="plan-heading" className="plan-title">
                  Proposed actions ({pendingPlan.length})
                </h3>
                <p className="plan-sub">
                  Inspect the generated tool calls and stage preview before applying.
                </p>
              </div>
            </div>

            <ol className="plan-list">
              {pendingPlan.map((act) => {
                const checked = selectedActionIds.has(act.action_id);
                return (
                  <li key={act.action_id} className="plan-item">
                    <input
                      type="checkbox"
                      id={`act_${act.action_id}`}
                      checked={checked}
                      onChange={() => onToggleActionSelect(act.action_id)}
                    />
                    <label className="plan-item-body" htmlFor={`act_${act.action_id}`}>
                      <div className="plan-item-top">
                        <span className="plan-item-summary">{act.summary}</span>
                        {act.estimated_impact ? (
                          <span className="impact-pill mono">
                            {act.estimated_impact}
                          </span>
                        ) : null}
                      </div>
                      <code className="plan-item-json mono">
                        {act.tool}({JSON.stringify(act.params)})
                      </code>
                    </label>
                  </li>
                );
              })}
            </ol>

            <div className="plan-actions">
              <button
                type="button"
                className="btn btn-primary"
                disabled={selectedCount === 0 || activity.active}
                onClick={onApplyPlan}
              >
                <Play size={14} />
                <span>
                  {selectedCount === 1
                    ? "Apply 1 action"
                    : `Apply ${selectedCount} actions`}
                </span>
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                disabled={activity.active}
                onClick={onDismissPlan}
              >
                <X size={14} />
                <span>Dismiss</span>
              </button>
            </div>
          </section>
        ) : null}

        {/* Audit Timeline */}
        <AuditTimeline
          entries={auditTrail}
          document={doc}
          isBusy={activity.active}
          onToggleOperation={onToggleOperation}
        />
      </div>

      {/* Prompt Composer */}
      <form className="composer" onSubmit={handleSubmit}>
        <label htmlFor="prompt-input" className="visually-hidden">
          Describe what you want to do to your PDF
        </label>
        <textarea
          ref={promptInputRef}
          id="prompt-input"
          rows={2}
          value={prompt}
          onChange={(e) => onChangePrompt(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Describe what to do (e.g., “I just want the last page as a PDF” or “Remove page 2 and compress”)…"
        />
        <div className="composer-bar">
          <label className="toggle-label">
            <input
              type="checkbox"
              checked={autoApply}
              onChange={(e) => onChangeAutoApply(e.target.checked)}
            />
            <span>Auto-apply without previewing plan</span>
          </label>

          <button
            type="submit"
            className="btn btn-primary"
            disabled={activity.active || !prompt.trim()}
          >
            <Send size={14} />
            <span>{autoApply ? "Run actions" : "Plan actions"}</span>
          </button>
        </div>
      </form>
    </aside>
  );
}
