import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "./api";
import { GuideDialog, PreviewDialog, ResetDialog } from "./components/Dialogs";
import { DocumentStage } from "./components/DocumentStage";
import { OperatorPanel } from "./components/OperatorPanel";
import { TopBar } from "./components/TopBar";
import type {
  ActivityProgress,
  FeedMessage,
  HealthStatus,
  SessionState,
  ToolCatalogItem,
} from "./types";

const SESSION_STORAGE_KEY = "folio_pdf_session_id";
const THEME_STORAGE_KEY = "folio_pdf_theme";

const IDLE_ACTIVITY: ActivityProgress = {
  active: false,
  phase: "connecting",
  message: "",
  streamTokens: "",
  startedAt: 0,
};

function makeMsg(role: FeedMessage["role"], text: string): FeedMessage {
  return {
    id: `${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
    role,
    text,
    timestamp: new Date().toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
    }),
  };
}

function resolveInitialTheme(): "light" | "dark" {
  const saved = localStorage.getItem(THEME_STORAGE_KEY);
  if (saved === "light" || saved === "dark") return saved;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
}

export function App() {
  const [session, setSession] = useState<SessionState | null>(null);
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [toolsCatalog, setToolsCatalog] = useState<ToolCatalogItem[]>([]);
  const [theme, setTheme] = useState<"light" | "dark">(resolveInitialTheme);
  const [activeTab, setActiveTab] = useState<"pages" | "outputs">("pages");
  const [prompt, setPrompt] = useState("");
  const [autoApply, setAutoApply] = useState(false);
  const [selectedActionIds, setSelectedActionIds] = useState<Set<string>>(
    () => new Set()
  );
  const [messages, setMessages] = useState<FeedMessage[]>([]);
  const [activity, setActivity] = useState<ActivityProgress>(IDLE_ACTIVITY);
  const [preview, setPreview] = useState<{
    title: string;
    src: string;
    caption: string;
  } | null>(null);
  const [resetOpen, setResetOpen] = useState(false);
  const [guideOpen, setGuideOpen] = useState(false);

  const pdfInputRef = useRef<HTMLInputElement>(null);
  const imagesInputRef = useRef<HTMLInputElement>(null);
  const promptInputRef = useRef<HTMLTextAreaElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const lastPromptRef = useRef("");

  // Sync theme attribute to <html>
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem(THEME_STORAGE_KEY, theme);
  }, [theme]);

  // Global keyboard shortcut: Cmd/Ctrl+K or '/' focuses prompt
  useEffect(() => {
    function onKeyDown(e: globalThis.KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        promptInputRef.current?.focus();
      } else if (
        e.key === "/" &&
        document.activeElement?.tagName !== "TEXTAREA" &&
        document.activeElement?.tagName !== "INPUT"
      ) {
        e.preventDefault();
        promptInputRef.current?.focus();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const applySessionState = useCallback((next: SessionState) => {
    setSession(next);
    setSelectedActionIds(new Set(next.pending_plan.map((a) => a.action_id)));
  }, []);

  // Initialize session and model health in parallel (no waterfall)
  useEffect(() => {
    let cancelled = false;
    async function bootstrap() {
      const savedId = localStorage.getItem(SESSION_STORAGE_KEY);
      const sessionPromise = savedId
        ? api.getSession(savedId).catch(() => {
            localStorage.removeItem(SESSION_STORAGE_KEY);
            return api.createSession();
          })
        : api.createSession();

      const [sessResult, healthResult, toolsResult] = await Promise.allSettled([
        sessionPromise,
        api.getHealth(),
        api.getToolsCatalog(),
      ]);

      if (cancelled) return;

      if (sessResult.status === "fulfilled") {
        localStorage.setItem(SESSION_STORAGE_KEY, sessResult.value.session_id);
        applySessionState(sessResult.value);
      } else {
        setMessages((prev) => [
          ...prev,
          makeMsg("error", `Failed to start session: ${sessResult.reason}`),
        ]);
      }

      if (healthResult.status === "fulfilled") {
        setHealth(healthResult.value);
      }
      if (toolsResult.status === "fulfilled") {
        setToolsCatalog(toolsResult.value.tools);
      }
    }
    bootstrap();
    return () => {
      cancelled = true;
    };
  }, [applySessionState]);

  const appendMessage = useCallback(
    (role: FeedMessage["role"], text: string) => {
      if (!text) return;
      setMessages((prev) => [...prev, makeMsg(role, text)]);
    },
    []
  );

  async function handleUploadPdf(file: File) {
    if (!session) return;
    setActivity({
      active: true,
      phase: "uploading",
      message: `Uploading & rendering ${file.name}…`,
      streamTokens: "",
      startedAt: performance.now(),
    });
    try {
      const next = await api.uploadPdf(session.session_id, file);
      applySessionState(next);
      setActiveTab("pages");
      appendMessage("assistant", next.last_message);
    } catch (err) {
      appendMessage(
        "error",
        err instanceof Error ? err.message : "Failed to upload PDF"
      );
    } finally {
      setActivity(IDLE_ACTIVITY);
    }
  }

  async function handleUploadExtraFiles(files: File[]) {
    if (!session || files.length === 0) return;
    setActivity({
      active: true,
      phase: "uploading",
      message: `Adding ${files.length} workspace file(s)…`,
      streamTokens: "",
      startedAt: performance.now(),
    });
    try {
      const next = await api.uploadExtraFiles(session.session_id, files);
      applySessionState(next);
      setActiveTab("outputs");
      appendMessage("assistant", next.last_message);
    } catch (err) {
      appendMessage(
        "error",
        err instanceof Error ? err.message : "Failed to upload files"
      );
    } finally {
      setActivity(IDLE_ACTIVITY);
    }
  }

  function handleDropFiles(primaryPdf: File | null, extraFiles: File[]) {
    if (primaryPdf) void handleUploadPdf(primaryPdf);
    if (extraFiles.length > 0) void handleUploadExtraFiles(extraFiles);
  }

  function focusTabFromTrail(next: SessionState) {
    const latest = next.audit_trail[next.audit_trail.length - 1];
    if (!latest) return;
    const exportTools = new Set([
      "pdf_to_images",
      "pdf_to_jpg",
      "pdf_to_png",
      "pdf_to_word",
      "pdf_to_excel",
      "pdf_to_powerpoint",
      "pdf_to_html",
      "pdf_to_text",
      "pdf_to_markdown",
      "split_pdf",
      "security_check",
    ]);
    if (exportTools.has(latest.tool)) setActiveTab("outputs");
    else setActiveTab("pages");
  }

  async function handleSubmitPrompt() {
    if (!session || activity.active) return;
    const trimmed = prompt.trim();
    if (!trimmed) return;

    lastPromptRef.current = trimmed;
    appendMessage("user", trimmed);
    setPrompt("");

    const controller = new AbortController();
    abortRef.current = controller;

    setActivity({
      active: true,
      phase: "connecting",
      message: `Connecting to ${health?.llm.model || "qwen3.5-2b"}…`,
      streamTokens: "",
      startedAt: performance.now(),
    });

    try {
      await api.streamChatPlan(
        session.session_id,
        trimmed,
        autoApply,
        {
          onStatus: (message) => {
            setActivity((prev) => ({
              ...prev,
              phase: "connecting",
              message,
            }));
          },
          onToken: (token) => {
            setActivity((prev) => ({
              ...prev,
              phase: "streaming",
              message: "Streaming tool plan…",
              streamTokens: prev.streamTokens + token,
            }));
          },
          onPlanned: (reply, nextState) => {
            applySessionState(nextState);
            appendMessage("assistant", reply);
          },
          onExecuted: (reply, nextState) => {
            applySessionState(nextState);
            appendMessage("assistant", reply);
            focusTabFromTrail(nextState);
          },
          onError: (message) => {
            appendMessage("error", message);
          },
        },
        controller.signal
      );
    } catch (err) {
      if ((err as Error).name === "AbortError") {
        appendMessage("system", "Cancelled active model request.");
      } else {
        appendMessage(
          "error",
          err instanceof Error ? err.message : "Failed to plan actions"
        );
      }
    } finally {
      abortRef.current = null;
      setActivity(IDLE_ACTIVITY);
    }
  }

  async function handleApplyPlan() {
    if (!session) return;
    const selected = session.pending_plan.filter((a) =>
      selectedActionIds.has(a.action_id)
    );
    if (selected.length === 0) return;

    setActivity({
      active: true,
      phase: "executing",
      message: `Executing ${selected.length} action(s)…`,
      streamTokens: "",
      startedAt: performance.now(),
    });
    try {
      const next = await api.executePlan(
        session.session_id,
        selected,
        lastPromptRef.current
      );
      applySessionState(next);
      focusTabFromTrail(next);
      appendMessage(
        "system",
        `Executed ${selected.length} action(s) and recorded in audit trail.`
      );
    } catch (err) {
      appendMessage(
        "error",
        err instanceof Error ? err.message : "Failed to execute actions"
      );
    } finally {
      setActivity(IDLE_ACTIVITY);
    }
  }

  async function handleDismissPlan() {
    if (!session) return;
    try {
      const next = await api.dismissPlan(session.session_id);
      applySessionState(next);
    } catch (err) {
      appendMessage(
        "error",
        err instanceof Error ? err.message : "Failed to dismiss plan"
      );
    }
  }

  async function handleToggleOperation(
    opId: string,
    action: "revert" | "reapply"
  ) {
    if (!session) return;
    setActivity({
      active: true,
      phase: "replaying",
      message:
        action === "revert"
          ? "Reverting change & replaying remaining pipeline…"
          : "Re-applying change & replaying pipeline…",
      streamTokens: "",
      startedAt: performance.now(),
    });
    try {
      const next = await api.toggleOperation(session.session_id, opId, action);
      applySessionState(next);
      appendMessage(
        "system",
        action === "revert"
          ? "Reverted change and updated document state."
          : "Re-applied change and updated document state."
      );
    } catch (err) {
      appendMessage(
        "error",
        err instanceof Error ? err.message : "Failed to update operation"
      );
    } finally {
      setActivity(IDLE_ACTIVITY);
    }
  }

  async function handleResetAll() {
    setResetOpen(false);
    if (!session) return;
    setActivity({
      active: true,
      phase: "replaying",
      message: "Restoring original document (v0)…",
      streamTokens: "",
      startedAt: performance.now(),
    });
    try {
      const next = await api.resetSession(session.session_id);
      applySessionState(next);
      setActiveTab("pages");
      appendMessage("system", "Restored original uploaded document.");
    } catch (err) {
      appendMessage(
        "error",
        err instanceof Error ? err.message : "Failed to reset document"
      );
    } finally {
      setActivity(IDLE_ACTIVITY);
    }
  }

  return (
    <div className="app-shell">
      <a href="#workbench-main" className="skip-link">
        Skip to workbench
      </a>

      <TopBar
        sessionId={session?.session_id ?? ""}
        document={session?.document ?? null}
        health={health}
        isBusy={activity.active}
        theme={theme}
        onToggleTheme={() =>
          setTheme((prev) => (prev === "dark" ? "light" : "dark"))
        }
        onPickPdf={() => pdfInputRef.current?.click()}
        onPickImages={() => imagesInputRef.current?.click()}
      />

      <input
        ref={pdfInputRef}
        type="file"
        accept="application/pdf,.pdf"
        className="visually-hidden"
        aria-label="Upload a PDF file"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) void handleUploadPdf(f);
          e.target.value = "";
        }}
      />
      <input
        ref={imagesInputRef}
        type="file"
        accept=".pdf,.png,.jpg,.jpeg,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.html,.htm"
        multiple
        className="visually-hidden"
        aria-label="Upload extra PDFs, images, Office, or HTML files"
        onChange={(e) => {
          const list = Array.from(e.target.files || []);
          if (list.length) void handleUploadExtraFiles(list);
          e.target.value = "";
        }}
      />

      <main id="workbench-main" className="workbench" tabIndex={-1}>
        <DocumentStage
          activeTab={activeTab}
          onChangeTab={setActiveTab}
          document={session?.document ?? null}
          uploadedImages={session?.uploaded_images ?? []}
          uploadedPdfs={session?.uploaded_pdfs ?? []}
          uploadedDocs={session?.uploaded_docs ?? []}
          generatedImages={session?.generated_images ?? []}
          generatedFiles={session?.generated_files ?? []}
          generatedZips={session?.generated_zips ?? []}
          pendingPlan={session?.pending_plan ?? []}
          selectedActionIds={selectedActionIds}
          onDropFiles={handleDropFiles}
          onPickPdf={() => pdfInputRef.current?.click()}
          onPickExtraFiles={() => imagesInputRef.current?.click()}
          onPreview={(title, src, caption) => setPreview({ title, src, caption })}
        />

        <OperatorPanel
          prompt={prompt}
          onChangePrompt={setPrompt}
          autoApply={autoApply}
          onChangeAutoApply={setAutoApply}
          activity={activity}
          messages={messages}
          pendingPlan={session?.pending_plan ?? []}
          selectedActionIds={selectedActionIds}
          onToggleActionSelect={(actionId) =>
            setSelectedActionIds((prev) => {
              const next = new Set(prev);
              if (next.has(actionId)) next.delete(actionId);
              else next.add(actionId);
              return next;
            })
          }
          onApplyPlan={() => void handleApplyPlan()}
          onDismissPlan={() => void handleDismissPlan()}
          auditTrail={session?.audit_trail ?? []}
          document={session?.document ?? null}
          onSubmitPrompt={() => void handleSubmitPrompt()}
          onCancelStream={() => abortRef.current?.abort()}
          onToggleOperation={(opId, action) =>
            void handleToggleOperation(opId, action)
          }
          onOpenReset={() => setResetOpen(true)}
          onOpenGuide={() => setGuideOpen(true)}
          promptInputRef={promptInputRef}
        />
      </main>

      <PreviewDialog preview={preview} onClose={() => setPreview(null)} />
      <ResetDialog
        open={resetOpen}
        onConfirm={() => void handleResetAll()}
        onCancel={() => setResetOpen(false)}
      />
      <GuideDialog
        open={guideOpen}
        tools={toolsCatalog}
        onClose={() => setGuideOpen(false)}
        onPickExample={(example) => {
          setPrompt(example);
          promptInputRef.current?.focus();
        }}
      />
    </div>
  );
}

export default App;
