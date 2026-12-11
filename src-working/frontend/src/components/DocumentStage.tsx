import { useState, type DragEvent } from "react";
import {
  Archive,
  Download,
  FileSpreadsheet,
  FileText,
  FileUp,
  FolderOpen,
  ImagePlus,
  Images,
  ZoomIn,
} from "lucide-react";
import type { DocumentInfo, OutputArtifact, PlannedAction } from "../types";
import { formatBytes, savingsPercent } from "../utils/format";

interface DocumentStageProps {
  activeTab: "pages" | "outputs";
  onChangeTab: (tab: "pages" | "outputs") => void;
  document: DocumentInfo | null;
  uploadedImages: OutputArtifact[];
  uploadedPdfs: OutputArtifact[];
  uploadedDocs: OutputArtifact[];
  generatedImages: OutputArtifact[];
  generatedFiles: OutputArtifact[];
  generatedZips: OutputArtifact[];
  pendingPlan: PlannedAction[];
  selectedActionIds: Set<string>;
  onDropFiles: (primaryPdf: File | null, extraFiles: File[]) => void;
  onPickPdf: () => void;
  onPickExtraFiles: () => void;
  onPreview: (title: string, src: string, caption: string) => void;
}

export function DocumentStage({
  activeTab,
  onChangeTab,
  document: doc,
  uploadedImages,
  uploadedPdfs,
  uploadedDocs,
  generatedImages,
  generatedFiles,
  generatedZips,
  pendingPlan,
  selectedActionIds,
  onDropFiles,
  onPickPdf,
  onPickExtraFiles,
  onPreview,
}: DocumentStageProps) {
  const [isDragOver, setIsDragOver] = useState(false);

  const slatedRemove = new Set<number>();
  const slatedKeep = new Set<number>();
  if (doc && pendingPlan.length > 0) {
    for (const act of pendingPlan) {
      if (!selectedActionIds.has(act.action_id)) continue;
      const pages = Array.isArray(act.params?.pages)
        ? (act.params.pages as unknown[]).map(Number)
        : [];
      if (act.tool === "remove_pages") {
        for (const p of pages) slatedRemove.add(p);
      } else if (act.tool === "extract_pages" || act.tool === "keep_pages") {
        const keepSet = new Set(pages);
        for (let p = 1; p <= doc.page_count; p += 1) {
          if (keepSet.has(p)) slatedKeep.add(p);
          else slatedRemove.add(p);
        }
      }
    }
  }

  const totalExports =
    generatedImages.length +
    generatedFiles.length +
    uploadedImages.length +
    uploadedPdfs.length +
    uploadedDocs.length;
  const savedPct = doc ? savingsPercent(doc.original_size_bytes, doc.size_bytes) : 0;
  const latestZip =
    generatedZips.length > 0 ? generatedZips[generatedZips.length - 1] : null;

  function handleDragOver(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setIsDragOver(true);
  }

  function handleDragLeave(e: DragEvent<HTMLDivElement>) {
    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
      setIsDragOver(false);
    }
  }

  function handleDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setIsDragOver(false);
    const files = Array.from(e.dataTransfer?.files || []);
    if (!files.length) return;

    const pdfs = files.filter(
      (f) => f.type === "application/pdf" || f.name.toLowerCase().endsWith(".pdf")
    );
    const others = files.filter(
      (f) =>
        /\.(png|jpe?g|docx?|xlsx?|pptx?|html?)$/i.test(f.name) ||
        f.type === "image/png" ||
        f.type === "image/jpeg"
    );

    if (!doc && pdfs.length > 0) {
      // First PDF becomes primary; remaining PDFs + other files become extra workspace files
      onDropFiles(pdfs[0], [...pdfs.slice(1), ...others]);
    } else {
      // When a primary PDF is already loaded, dropped PDFs/Office/Images join workspace for merge/insert/convert
      onDropFiles(null, [...pdfs, ...others]);
    }
  }

  return (
    <section
      className="stage-pane"
      aria-labelledby="stage-heading"
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
    >
      <h2 id="stage-heading" className="visually-hidden">
        Document preview and exported files
      </h2>

      <div className="pane-toolbar">
        <div className="segmented-tabs" role="tablist" aria-label="Workspace views">
          <button
            type="button"
            role="tab"
            id="tab-pages"
            aria-selected={activeTab === "pages"}
            aria-controls="panel-pages"
            className={`seg-btn ${activeTab === "pages" ? "is-active" : ""}`}
            onClick={() => onChangeTab("pages")}
          >
            <FileText size={14} />
            <span>Pages</span>
            <span className="seg-count mono">{doc?.page_count ?? 0}</span>
          </button>

          <button
            type="button"
            role="tab"
            id="tab-outputs"
            aria-selected={activeTab === "outputs"}
            aria-controls="panel-outputs"
            className={`seg-btn ${activeTab === "outputs" ? "is-active" : ""}`}
            onClick={() => onChangeTab("outputs")}
          >
            <FolderOpen size={14} />
            <span>Files &amp; exports</span>
            <span className="seg-count mono">{totalExports}</span>
          </button>
        </div>

        {doc && savedPct > 0 ? (
          <div className="diff-chip mono">
            {formatBytes(doc.original_size_bytes)} → {formatBytes(doc.size_bytes)} (
            -{savedPct}%)
          </div>
        ) : null}
      </div>

      <div className={`stage-body ${isDragOver ? "is-dragover" : ""}`}>
        {isDragOver ? (
          <div className="drop-overlay" aria-hidden="true">
            <div className="drop-overlay-box">
              <FileUp size={28} />
              <p>Drop PDF, Images, Word, Excel, PowerPoint, or HTML</p>
            </div>
          </div>
        ) : null}

        {activeTab === "pages" ? (
          <div id="panel-pages" role="tabpanel" aria-labelledby="tab-pages">
            {!doc || doc.pages.length === 0 ? (
              <div className="empty-state">
                <div className="empty-card">
                  <div className="empty-glyph" aria-hidden="true">
                    <FileUp size={26} />
                  </div>
                  <h3>Drop a PDF or document files to start</h3>
                  <p>
                    Organize, optimize, OCR, convert (Word, Excel, PowerPoint, PNG/JPEG,
                    HTML, Markdown, PDF/A), edit, redact, or secure PDFs by describing
                    what you want.
                  </p>
                  <div className="empty-actions">
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={onPickPdf}
                    >
                      <FileUp size={15} />
                      <span>Choose PDF</span>
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={onPickExtraFiles}
                    >
                      <ImagePlus size={15} />
                      <span>Add images / Office / HTML</span>
                    </button>
                  </div>
                  <p className="shortcut-hint mono">
                    Tip: Press <kbd>⌘K</kbd> or <kbd>/</kbd> anytime to focus the prompt
                  </p>
                </div>
              </div>
            ) : (
              <div className="pages-grid">
                {doc.pages.map((page) => {
                  const willRemove = slatedRemove.has(page.page_number);
                  const willKeep = slatedKeep.has(page.page_number);
                  return (
                    <article
                      key={page.page_number}
                      className={`page-card ${
                        willRemove ? "is-will-remove" : willKeep ? "is-will-keep" : ""
                      }`}
                    >
                      <button
                        type="button"
                        className="page-thumb-btn"
                        aria-label={`Inspect page ${page.page_number}`}
                        onClick={() =>
                          onPreview(
                            `Page ${page.page_number}`,
                            page.thumbnail_url,
                            page.text_snippet ||
                              `${Math.round(page.width_pt)} × ${Math.round(
                                page.height_pt
                              )} pt`
                          )
                        }
                      >
                        <div className="page-sheet">
                          <img
                            src={page.thumbnail_url}
                            alt={`Page ${page.page_number}`}
                            loading="lazy"
                          />
                          <span className="zoom-hint" aria-hidden="true">
                            <ZoomIn size={14} />
                          </span>
                        </div>
                        {willRemove ? (
                          <span className="page-badge is-remove">Will remove</span>
                        ) : willKeep ? (
                          <span className="page-badge is-keep">Keep</span>
                        ) : null}
                      </button>

                      <div className="page-footer">
                        <div className="page-footer-top">
                          <span className="page-num mono">p.{page.page_number}</span>
                          <span className="page-dims mono">
                            {Math.round(page.width_pt)}×{Math.round(page.height_pt)}
                          </span>
                        </div>
                        {page.text_snippet ? (
                          <p className="page-snippet">{page.text_snippet}</p>
                        ) : null}
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </div>
        ) : (
          <div id="panel-outputs" role="tabpanel" aria-labelledby="tab-outputs">
            {totalExports === 0 ? (
              <div className="empty-state">
                <div className="empty-card">
                  <div className="empty-glyph" aria-hidden="true">
                    <Images size={26} />
                  </div>
                  <h3>No workspace files or exports yet</h3>
                  <p>
                    Convert PDFs to Word, Excel, PowerPoint, Markdown, HTML, PNG/JPEG,
                    or add extra PDFs, images, and Office documents to convert/merge.
                  </p>
                  <div className="empty-actions">
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={onPickExtraFiles}
                    >
                      <ImagePlus size={15} />
                      <span>Add files</span>
                    </button>
                  </div>
                </div>
              </div>
            ) : (
              <div className="outputs-stack">
                {latestZip ? (
                  <div className="zip-banner">
                    <div className="zip-banner-info">
                      <Archive size={16} />
                      <span>
                        <strong>{latestZip.filename}</strong>{" "}
                        <span className="mono">
                          ({formatBytes(latestZip.size_bytes)})
                        </span>
                      </span>
                    </div>
                    <a
                      className="btn btn-primary btn-sm"
                      href={latestZip.download_url}
                      download={latestZip.filename}
                    >
                      <Download size={14} />
                      <span>Download ZIP</span>
                    </a>
                  </div>
                ) : null}

                {generatedFiles.length > 0 ? (
                  <section className="outputs-group">
                    <h3 className="group-heading">
                      Exported documents &amp; reports ({generatedFiles.length})
                    </h3>
                    <div className="files-list">
                      {generatedFiles.map((item) => (
                        <FileRow key={item.artifact_id} item={item} />
                      ))}
                    </div>
                  </section>
                ) : null}

                {generatedImages.length > 0 ? (
                  <section className="outputs-group">
                    <h3 className="group-heading">
                      Exported images ({generatedImages.length})
                    </h3>
                    <div className="images-grid">
                      {generatedImages.map((item) => (
                        <ImageCard
                          key={item.artifact_id}
                          item={item}
                          onPreview={onPreview}
                        />
                      ))}
                    </div>
                  </section>
                ) : null}

                {uploadedImages.length > 0 ? (
                  <section className="outputs-group">
                    <h3 className="group-heading">
                      Uploaded images ({uploadedImages.length})
                    </h3>
                    <div className="images-grid">
                      {uploadedImages.map((item) => (
                        <ImageCard
                          key={item.artifact_id}
                          item={item}
                          onPreview={onPreview}
                        />
                      ))}
                    </div>
                  </section>
                ) : null}

                {uploadedPdfs.length > 0 || uploadedDocs.length > 0 ? (
                  <section className="outputs-group">
                    <h3 className="group-heading">
                      Extra workspace files ({uploadedPdfs.length + uploadedDocs.length})
                    </h3>
                    <div className="files-list">
                      {[...uploadedPdfs, ...uploadedDocs].map((item) => (
                        <FileRow key={item.artifact_id} item={item} />
                      ))}
                    </div>
                  </section>
                ) : null}
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}

function FileRow({ item }: { item: OutputArtifact }) {
  return (
    <div className="file-row">
      <div className="file-row-left">
        <FileSpreadsheet size={16} />
        <div>
          <div className="file-row-name">{item.filename}</div>
          <div className="file-row-meta mono">
            {item.mime_type} · {formatBytes(item.size_bytes)}
          </div>
        </div>
      </div>
      <a
        className="btn btn-secondary btn-sm"
        href={item.download_url}
        download={item.filename}
      >
        <Download size={13} />
        <span>Download</span>
      </a>
    </div>
  );
}

function ImageCard({
  item,
  onPreview,
}: {
  item: OutputArtifact;
  onPreview: (title: string, src: string, caption: string) => void;
}) {
  return (
    <article className="image-card">
      <button
        type="button"
        className="image-thumb-btn"
        aria-label={`Preview ${item.filename}`}
        onClick={() =>
          onPreview(
            item.filename,
            item.url,
            `${item.width ?? "?"} × ${item.height ?? "?"} px · ${formatBytes(
              item.size_bytes
            )}`
          )
        }
      >
        <img src={item.url} alt={item.filename} loading="lazy" />
      </button>
      <div className="image-card-body">
        <div className="image-card-name" title={item.filename}>
          {item.filename}
        </div>
        <div className="image-card-meta mono">
          {item.width ?? "?"}×{item.height ?? "?"} · {formatBytes(item.size_bytes)}
        </div>
        <a
          className="btn btn-secondary btn-sm"
          href={item.download_url}
          download={item.filename}
        >
          <Download size={13} />
          <span>Download</span>
        </a>
      </div>
    </article>
  );
}
