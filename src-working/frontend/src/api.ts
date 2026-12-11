import type { HealthStatus, PlannedAction, SessionState, ToolCatalogItem } from "./types";

async function fetchJson<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, options);
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (data?.detail) detail = String(data.detail);
    } catch {
      // ignore parse failure
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export function getHealth(): Promise<HealthStatus> {
  return fetchJson<HealthStatus>("/api/health");
}

export function getToolsCatalog(): Promise<{ count: number; tools: ToolCatalogItem[] }> {
  return fetchJson<{ count: number; tools: ToolCatalogItem[] }>("/api/tools");
}

export function createSession(): Promise<SessionState> {
  return fetchJson<SessionState>("/api/sessions", { method: "POST" });
}

export function getSession(sessionId: string): Promise<SessionState> {
  return fetchJson<SessionState>(`/api/sessions/${sessionId}`);
}

export function uploadPdf(sessionId: string, file: File): Promise<SessionState> {
  const form = new FormData();
  form.append("file", file);
  return fetchJson<SessionState>(`/api/sessions/${sessionId}/upload-pdf`, {
    method: "POST",
    body: form,
  });
}

export function uploadImages(sessionId: string, files: File[]): Promise<SessionState> {
  const form = new FormData();
  for (const file of files) {
    form.append("files", file);
  }
  return fetchJson<SessionState>(`/api/sessions/${sessionId}/upload-images`, {
    method: "POST",
    body: form,
  });
}

export function uploadExtraFiles(sessionId: string, files: File[]): Promise<SessionState> {
  const form = new FormData();
  for (const file of files) {
    form.append("files", file);
  }
  return fetchJson<SessionState>(`/api/sessions/${sessionId}/upload-files`, {
    method: "POST",
    body: form,
  });
}

export function executePlan(
  sessionId: string,
  actions: PlannedAction[],
  prompt: string
): Promise<SessionState> {
  return fetchJson<SessionState>(`/api/sessions/${sessionId}/execute`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ actions, prompt }),
  });
}

export function dismissPlan(sessionId: string): Promise<SessionState> {
  return fetchJson<SessionState>(`/api/sessions/${sessionId}/dismiss-plan`, {
    method: "POST",
  });
}

export function toggleOperation(
  sessionId: string,
  opId: string,
  action: "revert" | "reapply"
): Promise<SessionState> {
  return fetchJson<SessionState>(`/api/sessions/${sessionId}/operations/${opId}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action }),
  });
}

export function resetSession(sessionId: string): Promise<SessionState> {
  return fetchJson<SessionState>(`/api/sessions/${sessionId}/reset`, {
    method: "POST",
  });
}

export interface ChatStreamHandlers {
  onStatus: (message: string) => void;
  onToken: (token: string) => void;
  onPlanned: (reply: string, state: SessionState) => void;
  onExecuted: (reply: string, state: SessionState) => void;
  onError: (message: string) => void;
}

export async function streamChatPlan(
  sessionId: string,
  prompt: string,
  autoApply: boolean,
  handlers: ChatStreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch(`/api/sessions/${sessionId}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ prompt, auto_apply: autoApply }),
    signal,
  });

  if (!res.ok || !res.body) {
    throw new Error(`Model request failed (HTTP ${res.status})`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() || "";

    for (const block of blocks) {
      for (const line of block.split("\n")) {
        if (!line.startsWith("data: ")) continue;
        const raw = line.slice(6).trim();
        if (raw === "[DONE]") continue;
        const evt = JSON.parse(raw);
        if (evt.type === "status") handlers.onStatus(evt.message);
        else if (evt.type === "token") handlers.onToken(evt.token);
        else if (evt.type === "planned") handlers.onPlanned(evt.reply, evt.state);
        else if (evt.type === "executed") handlers.onExecuted(evt.reply, evt.state);
        else if (evt.type === "error") handlers.onError(evt.message);
      }
    }
  }
}
