const STORAGE_KEY = "folio_pdf_session_id";

const els = {
  docPillName: document.getElementById("doc-pill-name"),
  docPillMeta: document.getElementById("doc-pill-meta"),
  modelDot: document.getElementById("model-dot"),
  modelNameLabel: document.getElementById("model-name-label"),
  modelChip: document.getElementById("model-chip"),

  btnUploadPdf: document.getElementById("btn-upload-pdf"),
  btnUploadImages: document.getElementById("btn-upload-images"),
  btnEmptyPdf: document.getElementById("btn-empty-pdf"),
  btnEmptyImages: document.getElementById("btn-empty-images"),
  btnOutputsAddImages: document.getElementById("btn-outputs-add-images"),
  btnDownloadPdf: document.getElementById("btn-download-pdf"),
  inputPdf: document.getElementById("input-pdf"),
  inputImages: document.getElementById("input-images"),

  dropSurface: document.getElementById("drop-surface"),
  tabPages: document.getElementById("tab-pages"),
  tabOutputs: document.getElementById("tab-outputs"),
  panelPages: document.getElementById("panel-pages"),
  panelOutputs: document.getElementById("panel-outputs"),
  badgePageCount: document.getElementById("badge-page-count"),
  badgeImageCount: document.getElementById("badge-image-count"),
  stageSavingsBadge: document.getElementById("stage-savings-badge"),

  emptyStage: document.getElementById("empty-stage"),
  pagesGrid: document.getElementById("pages-grid"),
  outputsEmpty: document.getElementById("outputs-empty"),
  outputsContent: document.getElementById("outputs-content"),
  zipBar: document.getElementById("zip-bar"),
  generatedSection: document.getElementById("generated-section"),
  generatedGrid: document.getElementById("generated-grid"),
  uploadedSection: document.getElementById("uploaded-section"),
  uploadedGrid: document.getElementById("uploaded-grid"),

  btnResetAll: document.getElementById("btn-reset-all"),
  btnOpenGuide: document.getElementById("btn-open-guide"),
  exampleChips: document.getElementById("example-chips"),
  consoleScroll: document.getElementById("console-scroll"),
  agentBusyBanner: document.getElementById("agent-busy-banner"),
  agentBusyText: document.getElementById("agent-busy-text"),
  agentElapsed: document.getElementById("agent-elapsed"),
  messageFeed: document.getElementById("message-feed"),

  planCard: document.getElementById("plan-card"),
  planSubtitle: document.getElementById("plan-subtitle"),
  planList: document.getElementById("plan-list"),
  btnApplyPlan: document.getElementById("btn-apply-plan"),
  btnCancelPlan: document.getElementById("btn-cancel-plan"),

  auditCount: document.getElementById("audit-count"),
  auditList: document.getElementById("audit-list"),

  promptForm: document.getElementById("prompt-form"),
  promptInput: document.getElementById("prompt-input"),
  toggleAutoApply: document.getElementById("toggle-auto-apply"),
  btnSendPrompt: document.getElementById("btn-send-prompt"),

  liveAnnouncer: document.getElementById("live-announcer"),
  previewDialog: document.getElementById("preview-dialog"),
  previewDialogTitle: document.getElementById("preview-dialog-title"),
  previewDialogImg: document.getElementById("preview-dialog-img"),
  previewDialogCaption: document.getElementById("preview-dialog-caption"),
  resetDialog: document.getElementById("reset-dialog"),
  guideDialog: document.getElementById("guide-dialog"),
};

let currentState = null;
let lastUserPrompt = "";
let busyTimerId = null;
let busyStartTime = 0;
let checkedActionIds = new Set();

function formatBytes(bytes) {
  if (bytes == null) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function announce(text) {
  els.liveAnnouncer.textContent = "";
  window.setTimeout(() => {
    els.liveAnnouncer.textContent = text;
  }, 40);
}

function addMessage(role, text) {
  if (!text) return;
  const div = document.createElement("div");
  div.className = `msg-bubble is-${role}`;
  div.textContent = text;
  els.messageFeed.appendChild(div);
  els.consoleScroll.scrollTop = els.consoleScroll.scrollHeight;
}

function setBusy(isBusy, label = "Working…") {
  els.agentBusyBanner.hidden = !isBusy;
  els.btnSendPrompt.disabled = isBusy;
  els.btnApplyPlan.disabled = isBusy;
  els.btnCancelPlan.disabled = isBusy;

  if (isBusy) {
    els.agentBusyText.textContent = label;
    busyStartTime = performance.now();
    els.agentElapsed.textContent = "0.0s";
    window.clearInterval(busyTimerId);
    busyTimerId = window.setInterval(() => {
      const sec = ((performance.now() - busyStartTime) / 1000).toFixed(1);
      els.agentElapsed.textContent = `${sec}s`;
    }, 100);
  } else {
    window.clearInterval(busyTimerId);
    busyTimerId = null;
  }
}

function switchTab(target) {
  const showPages = target === "pages";
  els.tabPages.setAttribute("aria-selected", String(showPages));
  els.tabOutputs.setAttribute("aria-selected", String(!showPages));
  els.panelPages.hidden = !showPages;
  els.panelOutputs.hidden = showPages;
}

async function apiJson(url, options = {}) {
  const res = await fetch(url, options);
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (body.detail) detail = body.detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  return res.json();
}

async function ensureSession() {
  const saved = localStorage.getItem(STORAGE_KEY);
  if (saved) {
    try {
      const state = await apiJson(`/api/sessions/${saved}`);
      return state;
    } catch {
      localStorage.removeItem(STORAGE_KEY);
    }
  }
  const state = await apiJson("/api/sessions", { method: "POST" });
  localStorage.setItem(STORAGE_KEY, state.session_id);
  return state;
}

async function checkHealth() {
  try {
    const data = await apiJson("/api/health");
    const llm = data.llm || {};
    els.modelNameLabel.textContent = llm.model || "qwen3.5-2b";
    els.modelDot.classList.toggle("is-online", Boolean(llm.online));
    els.modelDot.classList.toggle("is-offline", !llm.online);
    els.modelChip.title = llm.online
      ? `Connected to ${llm.model}`
      : `Model offline or unreachable (${llm.error || llm.status || "error"})`;
  } catch {
    els.modelDot.classList.add("is-offline");
  }
}

function getSlatedRemovalPages() {
  const slated = new Set();
  const doc = currentState?.document;
  if (!currentState || !currentState.pending_plan || !doc) return slated;
  for (const act of currentState.pending_plan) {
    if (!checkedActionIds.has(act.action_id)) continue;
    if (act.tool === "remove_pages") {
      for (const p of act.params?.pages || []) slated.add(Number(p));
    } else if (act.tool === "keep_pages") {
      const keep = new Set((act.params?.pages || []).map(Number));
      for (let p = 1; p <= doc.page_count; p += 1) {
        if (!keep.has(p)) slated.add(p);
      }
    }
  }
  return slated;
}

function renderState(state) {
  currentState = state;
  const doc = state.document;

  // Sync checked actions whenever pending_plan changes
  const pendingIds = new Set((state.pending_plan || []).map((a) => a.action_id));
  if (pendingIds.size > 0) {
    const nextChecked = new Set();
    for (const id of pendingIds) {
      if (checkedActionIds.has(id) || checkedActionIds.size === 0) {
        nextChecked.add(id);
      }
    }
    if (nextChecked.size === 0) {
      for (const id of pendingIds) nextChecked.add(id);
    }
    checkedActionIds = nextChecked;
  } else {
    checkedActionIds = new Set();
  }

  // Topbar status
  if (doc) {
    els.docPillName.textContent = doc.filename;
    els.docPillMeta.textContent = `${doc.page_count} page${doc.page_count === 1 ? "" : "s"} · ${formatBytes(doc.size_bytes)}`;
    els.btnDownloadPdf.href = doc.download_url;
    els.btnDownloadPdf.setAttribute("download", doc.filename);
    els.btnDownloadPdf.classList.remove("is-hidden");
    els.badgePageCount.textContent = String(doc.page_count);
  } else {
    els.docPillName.textContent = "No document loaded";
    els.docPillMeta.textContent = "";
    els.btnDownloadPdf.classList.add("is-hidden");
    els.badgePageCount.textContent = "0";
  }

  // Size delta badge
  if (doc && doc.original_size_bytes && doc.size_bytes < doc.original_size_bytes) {
    const savedPct = Math.round(
      ((doc.original_size_bytes - doc.size_bytes) / doc.original_size_bytes) * 100
    );
    els.stageSavingsBadge.hidden = false;
    els.stageSavingsBadge.textContent = `${formatBytes(doc.original_size_bytes)} -> ${formatBytes(doc.size_bytes)} (${savedPct}% smaller)`;
  } else {
    els.stageSavingsBadge.hidden = true;
  }

  renderPagesGrid();
  renderOutputs();
  renderPendingPlan();
  renderAuditTrail();
}

function renderPagesGrid() {
  const doc = currentState?.document;
  if (!doc || !doc.pages.length) {
    els.emptyStage.hidden = false;
    els.pagesGrid.hidden = true;
    els.pagesGrid.innerHTML = "";
    return;
  }

  els.emptyStage.hidden = true;
  els.pagesGrid.hidden = false;
  els.pagesGrid.innerHTML = "";

  const slated = getSlatedRemovalPages();

  for (const page of doc.pages) {
    const card = document.createElement("article");
    const isRemovedPlanned = slated.has(page.page_number);
    card.className = `page-card${isRemovedPlanned ? " is-slated-remove" : ""}`;

    const thumbBtn = document.createElement("button");
    thumbBtn.type = "button";
    thumbBtn.className = "page-thumb-btn";
    thumbBtn.setAttribute("aria-label", `Inspect page ${page.page_number}`);

    const wrap = document.createElement("div");
    wrap.className = "page-thumb-wrap";

    const img = document.createElement("img");
    img.src = page.thumbnail_url;
    img.alt = `Page ${page.page_number} thumbnail`;
    img.loading = "lazy";
    wrap.appendChild(img);

    if (isRemovedPlanned) {
      const flag = document.createElement("span");
      flag.className = "page-flag";
      flag.textContent = "Will remove";
      wrap.appendChild(flag);
    }

    thumbBtn.appendChild(wrap);
    thumbBtn.addEventListener("click", () => {
      openPreviewModal(
        `Page ${page.page_number}`,
        page.thumbnail_url,
        page.text_snippet || `${Math.round(page.width_pt)} × ${Math.round(page.height_pt)} pt`
      );
    });

    const meta = document.createElement("div");
    meta.className = "page-meta";

    const top = document.createElement("div");
    top.className = "page-meta-top";

    const num = document.createElement("span");
    num.className = "page-num";
    num.textContent = `Page ${page.page_number}`;

    const dims = document.createElement("span");
    dims.className = "page-dims mono";
    dims.textContent = `${Math.round(page.width_pt)}×${Math.round(page.height_pt)}`;

    top.append(num, dims);
    meta.appendChild(top);

    if (page.text_snippet) {
      const snip = document.createElement("p");
      snip.className = "page-snippet";
      snip.textContent = page.text_snippet;
      meta.appendChild(snip);
    }

    card.append(thumbBtn, meta);
    els.pagesGrid.appendChild(card);
  }
}

function createImageCard(item) {
  const card = document.createElement("article");
  card.className = "image-card";

  const thumbBtn = document.createElement("button");
  thumbBtn.type = "button";
  thumbBtn.className = "image-card-thumb";
  thumbBtn.setAttribute("aria-label", `Preview ${item.filename}`);

  const img = document.createElement("img");
  img.src = item.url;
  img.alt = item.filename;
  img.loading = "lazy";
  thumbBtn.appendChild(img);
  thumbBtn.addEventListener("click", () => {
    openPreviewModal(
      item.filename,
      item.url,
      `${item.width} × ${item.height} px · ${formatBytes(item.size_bytes)}`
    );
  });

  const body = document.createElement("div");
  body.className = "image-card-body";

  const name = document.createElement("div");
  name.className = "image-card-name";
  name.textContent = item.filename;

  const meta = document.createElement("div");
  meta.className = "image-card-meta mono";
  meta.textContent = `${item.width || "?"}×${item.height || "?"} · ${formatBytes(item.size_bytes)}`;

  const dl = document.createElement("a");
  dl.className = "btn btn-secondary btn-sm";
  dl.href = item.download_url;
  dl.setAttribute("download", item.filename);
  dl.textContent = "Download";

  body.append(name, meta, dl);
  card.append(thumbBtn, body);
  return card;
}

function renderOutputs() {
  const gen = currentState?.generated_images || [];
  const up = currentState?.uploaded_images || [];
  const zips = currentState?.generated_zips || [];
  const totalCount = gen.length + up.length;

  els.badgeImageCount.textContent = String(totalCount);

  if (totalCount === 0) {
    els.outputsEmpty.hidden = false;
    els.outputsContent.hidden = true;
    return;
  }

  els.outputsEmpty.hidden = true;
  els.outputsContent.hidden = false;

  // ZIP bar for latest export
  if (zips.length > 0) {
    const latestZip = zips[zips.length - 1];
    els.zipBar.hidden = false;
    els.zipBar.innerHTML = "";
    const label = document.createElement("span");
    label.className = "zip-bar-label";
    label.textContent = `Archive ready: ${latestZip.filename} (${formatBytes(latestZip.size_bytes)})`;
    const link = document.createElement("a");
    link.className = "btn btn-primary btn-sm";
    link.href = latestZip.download_url;
    link.setAttribute("download", latestZip.filename);
    link.textContent = "Download ZIP";
    els.zipBar.append(label, link);
  } else {
    els.zipBar.hidden = true;
  }

  els.generatedSection.hidden = gen.length === 0;
  els.generatedGrid.innerHTML = "";
  for (const item of gen) {
    els.generatedGrid.appendChild(createImageCard(item));
  }

  els.uploadedSection.hidden = up.length === 0;
  els.uploadedGrid.innerHTML = "";
  for (const item of up) {
    els.uploadedGrid.appendChild(createImageCard(item));
  }
}

function renderPendingPlan() {
  const plan = currentState?.pending_plan || [];
  if (plan.length === 0) {
    els.planCard.hidden = true;
    els.planList.innerHTML = "";
    return;
  }

  els.planCard.hidden = false;
  els.planList.innerHTML = "";

  for (const act of plan) {
    const li = document.createElement("li");
    li.className = "plan-item";

    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.id = `plan_${act.action_id}`;
    cb.checked = checkedActionIds.has(act.action_id);
    cb.addEventListener("change", () => {
      if (cb.checked) checkedActionIds.add(act.action_id);
      else checkedActionIds.delete(act.action_id);
      updateApplyButtonState();
      renderPagesGrid();
    });

    const label = document.createElement("label");
    label.className = "plan-item-body";
    label.htmlFor = cb.id;

    const title = document.createElement("div");
    title.className = "plan-item-title";
    title.textContent = act.summary;

    const params = document.createElement("div");
    params.className = "plan-item-params mono";
    params.textContent = `${act.tool} · ${act.estimated_impact || JSON.stringify(act.params)}`;

    label.append(title, params);
    li.append(cb, label);
    els.planList.appendChild(li);
  }
  updateApplyButtonState();
}

function updateApplyButtonState() {
  const count = checkedActionIds.size;
  els.btnApplyPlan.disabled = count === 0;
  els.btnApplyPlan.textContent =
    count === 1 ? "Apply 1 action" : `Apply ${count} actions`;
}

function renderAuditTrail() {
  const trail = currentState?.audit_trail || [];
  const activeCount = trail.filter((t) => t.status === "active").length;
  els.auditCount.textContent = `${activeCount} active / ${trail.length} total`;
  els.btnResetAll.disabled = activeCount === 0;

  els.auditList.innerHTML = "";
  if (trail.length === 0) {
    const empty = document.createElement("li");
    empty.className = "audit-empty";
    empty.textContent =
      "No edits applied yet. Describe an action below to start building a reversible audit trail.";
    els.auditList.appendChild(empty);
    return;
  }

  // Show newest first so recent edits sit right at the top
  const reversed = [...trail].reverse();
  for (const op of reversed) {
    const li = document.createElement("li");
    li.className = `audit-item is-${op.status}`;

    const top = document.createElement("div");
    top.className = "audit-top";

    const titleGroup = document.createElement("div");
    titleGroup.className = "audit-title-group";

    const seq = document.createElement("span");
    seq.className = "audit-seq mono";
    seq.textContent = `#${op.seq}`;

    const statusBadge = document.createElement("span");
    statusBadge.className = `audit-status-badge is-${op.status}`;
    if (op.status === "active") {
      statusBadge.textContent = "✓ Applied";
    } else if (op.status === "reverted") {
      statusBadge.textContent = "↺ Reverted";
    } else {
      statusBadge.textContent = "⚠ Conflict";
    }

    titleGroup.append(seq, statusBadge);

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    if (op.status === "reverted") {
      toggleBtn.className = "btn btn-reapply btn-sm";
      toggleBtn.textContent = "Re-apply";
      toggleBtn.setAttribute("aria-label", `Re-apply change ${op.seq}: ${op.summary}`);
      toggleBtn.addEventListener("click", () => handleToggleOp(op.op_id, "reapply"));
    } else {
      toggleBtn.className = "btn btn-revert btn-sm";
      toggleBtn.textContent = "Revert";
      toggleBtn.setAttribute("aria-label", `Revert change ${op.seq}: ${op.summary}`);
      toggleBtn.addEventListener("click", () => handleToggleOp(op.op_id, "revert"));
    }

    top.append(titleGroup, toggleBtn);

    const summary = document.createElement("div");
    summary.className = "audit-summary";
    summary.textContent = op.summary;

    const details = document.createElement("div");
    details.className = "audit-details mono";
    details.textContent = op.details || op.tool;

    li.append(top, summary, details);

    if (op.prompt) {
      const p = document.createElement("div");
      p.className = "audit-prompt";
      p.textContent = `Prompt: “${op.prompt}”`;
      li.appendChild(p);
    }

    els.auditList.appendChild(li);
  }
}

function openPreviewModal(title, src, caption) {
  els.previewDialogTitle.textContent = title;
  els.previewDialogImg.src = src;
  els.previewDialogCaption.textContent = caption;
  els.previewDialog.showModal();
}

async function handlePdfUpload(file) {
  if (!file || !currentState) return;
  setBusy(true, `Uploading ${file.name}…`);
  try {
    const form = new FormData();
    form.append("file", file);
    const next = await apiJson(`/api/sessions/${currentState.session_id}/upload-pdf`, {
      method: "POST",
      body: form,
    });
    renderState(next);
    switchTab("pages");
    addMessage("assistant", next.last_message);
    announce(next.last_message);
  } catch (err) {
    addMessage("error", err.message);
  } finally {
    setBusy(false);
  }
}

async function handleImagesUpload(fileList) {
  if (!fileList || !fileList.length || !currentState) return;
  setBusy(true, `Uploading ${fileList.length} image(s)…`);
  try {
    const form = new FormData();
    for (const file of fileList) {
      form.append("files", file);
    }
    const next = await apiJson(`/api/sessions/${currentState.session_id}/upload-images`, {
      method: "POST",
      body: form,
    });
    renderState(next);
    if (!next.document) {
      switchTab("outputs");
    }
    addMessage("assistant", next.last_message);
    announce(next.last_message);
  } catch (err) {
    addMessage("error", err.message);
  } finally {
    setBusy(false);
  }
}

async function handlePromptSubmit(event) {
  event.preventDefault();
  if (!currentState) return;
  const prompt = els.promptInput.value.trim();
  if (!prompt) return;

  lastUserPrompt = prompt;
  const autoApply = els.toggleAutoApply.checked;
  addMessage("user", prompt);
  els.promptInput.value = "";
  setBusy(true, `Asking ${els.modelNameLabel.textContent}…`);

  try {
    const res = await fetch(`/api/sessions/${currentState.session_id}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt, auto_apply: autoApply }),
    });
    if (!res.ok) {
      throw new Error(`Server returned ${res.status}`);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const parts = buffer.split("\n\n");
      buffer = parts.pop() || "";

      for (const block of parts) {
        for (const line of block.split("\n")) {
          if (!line.startsWith("data: ")) continue;
          const payload = line.slice(6).trim();
          if (payload === "[DONE]") continue;
          const evt = JSON.parse(payload);
          if (evt.type === "status") {
            els.agentBusyText.textContent = evt.message;
          } else if (evt.type === "planned" || evt.type === "executed") {
            renderState(evt.state);
            addMessage("assistant", evt.reply);
            announce(evt.reply);
            if (evt.type === "executed") {
              maybeSwitchTabAfterExecution(evt.state);
            }
          } else if (evt.type === "error") {
            addMessage("error", evt.message);
          }
        }
      }
    }
  } catch (err) {
    addMessage("error", err.message);
  } finally {
    setBusy(false);
  }
}

function maybeSwitchTabAfterExecution(state) {
  const trail = state.audit_trail || [];
  if (!trail.length) return;
  const latest = trail[trail.length - 1];
  if (latest.tool === "pdf_to_images") {
    switchTab("outputs");
  } else if (
    latest.tool === "images_to_pdf" ||
    latest.tool === "remove_pages" ||
    latest.tool === "keep_pages" ||
    latest.tool === "compress_pdf"
  ) {
    switchTab("pages");
  }
}

async function handleApplyPlan() {
  if (!currentState) return;
  const selected = (currentState.pending_plan || []).filter((a) =>
    checkedActionIds.has(a.action_id)
  );
  if (!selected.length) return;

  setBusy(true, `Applying ${selected.length} action(s)…`);
  try {
    const next = await apiJson(`/api/sessions/${currentState.session_id}/execute`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ actions: selected, prompt: lastUserPrompt }),
    });
    renderState(next);
    maybeSwitchTabAfterExecution(next);
    announce(`Applied ${selected.length} action(s).`);
  } catch (err) {
    addMessage("error", err.message);
  } finally {
    setBusy(false);
  }
}

async function handleDismissPlan() {
  if (!currentState) return;
  const next = await apiJson(`/api/sessions/${currentState.session_id}/dismiss-plan`, {
    method: "POST",
  });
  renderState(next);
}

async function handleToggleOp(opId, action) {
  if (!currentState) return;
  setBusy(true, action === "revert" ? "Reverting change and replaying pipeline…" : "Re-applying change…");
  try {
    const next = await apiJson(
      `/api/sessions/${currentState.session_id}/operations/${opId}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action }),
      }
    );
    renderState(next);
    announce(action === "revert" ? "Change reverted." : "Change re-applied.");
  } catch (err) {
    addMessage("error", err.message);
  } finally {
    setBusy(false);
  }
}

function wireEvents() {
  els.btnUploadPdf.addEventListener("click", () => els.inputPdf.click());
  els.btnEmptyPdf.addEventListener("click", () => els.inputPdf.click());
  els.btnUploadImages.addEventListener("click", () => els.inputImages.click());
  els.btnEmptyImages.addEventListener("click", () => els.inputImages.click());
  els.btnOutputsAddImages.addEventListener("click", () => els.inputImages.click());

  els.inputPdf.addEventListener("change", (e) => {
    const file = e.target.files?.[0];
    if (file) handlePdfUpload(file);
    e.target.value = "";
  });

  els.inputImages.addEventListener("change", (e) => {
    if (e.target.files?.length) handleImagesUpload(e.target.files);
    e.target.value = "";
  });

  els.tabPages.addEventListener("click", () => switchTab("pages"));
  els.tabOutputs.addEventListener("click", () => switchTab("outputs"));

  // Drag & drop PDF or images onto document stage
  els.dropSurface.addEventListener("dragover", (e) => {
    e.preventDefault();
    els.dropSurface.classList.add("is-dragover");
  });
  els.dropSurface.addEventListener("dragleave", (e) => {
    if (!els.dropSurface.contains(e.relatedTarget)) {
      els.dropSurface.classList.remove("is-dragover");
    }
  });
  els.dropSurface.addEventListener("drop", (e) => {
    e.preventDefault();
    els.dropSurface.classList.remove("is-dragover");
    const files = Array.from(e.dataTransfer?.files || []);
    if (!files.length) return;
    const pdf = files.find(
      (f) => f.type === "application/pdf" || f.name.toLowerCase().endsWith(".pdf")
    );
    const imgs = files.filter((f) =>
      /\.(png|jpe?g)$/i.test(f.name) || f.type === "image/png" || f.type === "image/jpeg"
    );
    if (pdf) handlePdfUpload(pdf);
    if (imgs.length) handleImagesUpload(imgs);
  });

  // Example chips
  els.exampleChips.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-prompt]");
    if (!btn) return;
    els.promptInput.value = btn.getAttribute("data-prompt") || "";
    els.promptInput.focus();
  });

  // Prompt submit & Enter-to-send
  els.promptForm.addEventListener("submit", handlePromptSubmit);
  els.promptInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      els.promptForm.requestSubmit();
    }
  });

  els.toggleAutoApply.addEventListener("change", () => {
    els.btnSendPrompt.textContent = els.toggleAutoApply.checked
      ? "Run actions"
      : "Plan actions";
  });

  els.btnApplyPlan.addEventListener("click", handleApplyPlan);
  els.btnCancelPlan.addEventListener("click", handleDismissPlan);

  els.btnResetAll.addEventListener("click", () => els.resetDialog.showModal());
  els.btnOpenGuide.addEventListener("click", () => els.guideDialog.showModal());
  els.guideDialog.addEventListener("close", () => {
    els.guideDialog.returnValue = "";
  });
  els.resetDialog.addEventListener("close", async () => {
    const choice = els.resetDialog.returnValue;
    els.resetDialog.returnValue = "";
    if (choice === "confirm" && currentState) {
      setBusy(true, "Resetting document to original…");
      try {
        const next = await apiJson(`/api/sessions/${currentState.session_id}/reset`, {
          method: "POST",
        });
        renderState(next);
        announce("Document reset to original.");
      } catch (err) {
        addMessage("error", err.message);
      } finally {
        setBusy(false);
      }
    }
  });

  els.previewDialog.addEventListener("close", () => {
    els.previewDialog.returnValue = "";
  });

  // Fallback light dismiss for browsers without <dialog closedby="any">
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const outside = (e, dialog) => {
      const r = dialog.getBoundingClientRect();
      return (
        e.clientX < r.left ||
        e.clientX > r.right ||
        e.clientY < r.top ||
        e.clientY > r.bottom
      );
    };
    for (const dialog of [els.previewDialog, els.guideDialog]) {
      let pressedOutside = false;
      dialog.addEventListener("pointerdown", (e) => {
        pressedOutside = outside(e, dialog);
      });
      dialog.addEventListener("pointerup", (e) => {
        if (pressedOutside && outside(e, dialog)) {
          dialog.close();
        }
      });
    }
  }
}

async function init() {
  wireEvents();
  try {
    const [state] = await Promise.all([ensureSession(), checkHealth()]);
    renderState(state);
  } catch (err) {
    addMessage("error", `Failed to initialize session: ${err.message}`);
  }
}

init();
