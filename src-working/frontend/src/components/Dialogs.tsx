import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import type { ToolCatalogItem } from "../types";

interface PreviewDialogProps {
  preview: { title: string; src: string; caption: string } | null;
  onClose: () => void;
}

export function PreviewDialog({ preview, onClose }: PreviewDialogProps) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (preview && !dialog.open) {
      dialog.showModal();
    } else if (!preview && dialog.open) {
      dialog.close();
    }
  }, [preview]);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog || "closedBy" in HTMLDialogElement.prototype) return;
    const outside = (e: PointerEvent) => {
      const r = dialog.getBoundingClientRect();
      return (
        e.clientX < r.left ||
        e.clientX > r.right ||
        e.clientY < r.top ||
        e.clientY > r.bottom
      );
    };
    let pressedOutside = false;
    const onDown = (e: PointerEvent) => {
      pressedOutside = outside(e);
    };
    const onUp = (e: PointerEvent) => {
      if (pressedOutside && outside(e)) dialog.close();
    };
    dialog.addEventListener("pointerdown", onDown);
    dialog.addEventListener("pointerup", onUp);
    return () => {
      dialog.removeEventListener("pointerdown", onDown);
      dialog.removeEventListener("pointerup", onUp);
    };
  }, []);

  return (
    <dialog
      ref={ref}
      aria-labelledby="preview-dialog-title"
      {...({ closedby: "any" } as Record<string, string>)}
      onClose={() => {
        if (ref.current) ref.current.returnValue = "";
        onClose();
      }}
    >
      <div className="dialog-head">
        <h1 id="preview-dialog-title" className="dialog-title">
          {preview?.title || "Preview"}
        </h1>
        <form method="dialog">
          <button type="submit" className="btn btn-ghost btn-sm" aria-label="Close">
            <X size={15} />
            <span>Close</span>
          </button>
        </form>
      </div>
      {preview ? (
        <div className="dialog-body">
          <img src={preview.src} alt={preview.title} />
          <p className="dialog-caption">{preview.caption}</p>
        </div>
      ) : null}
    </dialog>
  );
}

interface ResetDialogProps {
  open: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export function ResetDialog({ open, onConfirm, onCancel }: ResetDialogProps) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  return (
    <dialog
      ref={ref}
      aria-labelledby="reset-dialog-title"
      onClose={() => {
        const val = ref.current?.returnValue || "";
        if (ref.current) ref.current.returnValue = "";
        if (val === "confirm") onConfirm();
        else onCancel();
      }}
    >
      <h1 id="reset-dialog-title" className="dialog-title">
        Revert all changes?
      </h1>
      <p className="dialog-desc">
        This restores your original uploaded PDF and marks every audit trail step as
        reverted. You can still re-apply any individual step later.
      </p>
      <form method="dialog" className="dialog-actions">
        <button type="submit" value="cancel" className="btn btn-secondary" autoFocus>
          Cancel
        </button>
        <button type="submit" value="confirm" className="btn btn-danger">
          Revert all changes
        </button>
      </form>
    </dialog>
  );
}

interface GuideDialogProps {
  open: boolean;
  tools: ToolCatalogItem[];
  onClose: () => void;
  onPickExample: (prompt: string) => void;
}

const CATEGORIES: Array<{ id: string; label: string }> = [
  { id: "all", label: "All" },
  { id: "organize", label: "Organize" },
  { id: "optimize", label: "Optimize" },
  { id: "convert", label: "Convert" },
  { id: "edit", label: "Edit" },
  { id: "security", label: "Security" },
];

function extractPromptFromExample(example: string): string {
  const m = example.match(/^"([^"]+)"/);
  return m ? m[1] : example;
}

export function GuideDialog({ open, tools, onClose, onPickExample }: GuideDialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const [cat, setCat] = useState("all");

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  const filtered = cat === "all" ? tools : tools.filter((t) => t.category === cat);

  return (
    <dialog
      ref={ref}
      aria-labelledby="guide-dialog-title"
      {...({ closedby: "any" } as Record<string, string>)}
      onClose={() => {
        if (ref.current) ref.current.returnValue = "";
        onClose();
      }}
    >
      <div className="dialog-head">
        <h1 id="guide-dialog-title" className="dialog-title">
          Tool catalog &amp; prompt guide ({tools.length} tools)
        </h1>
        <form method="dialog">
          <button type="submit" className="btn btn-ghost btn-sm">
            <X size={15} />
            <span>Close</span>
          </button>
        </form>
      </div>
      <div className="guide-body">
        <p className="dialog-desc">
          Our Hybrid ToolRAG retriever (BM25 + RRF) selects the top relevant tools per
          prompt so the model stays fast and accurate. Pick any category or click Use.
        </p>
        <div className="cat-tabs" role="tablist" aria-label="Tool categories">
          {CATEGORIES.map((c) => (
            <button
              key={c.id}
              type="button"
              role="tab"
              aria-selected={cat === c.id}
              className={`cat-pill ${cat === c.id ? "is-active" : ""}`}
              onClick={() => setCat(c.id)}
            >
              {c.label}
            </button>
          ))}
        </div>
        <div className="guide-grid guide-scroll">
          {filtered.map((item) => {
            const sample = extractPromptFromExample(item.example);
            return (
              <div key={item.name} className="guide-row">
                <div>
                  <div className="guide-row-head">
                    <code className="tool-tag mono">{item.name}</code>
                    <span className="impact-pill mono">{item.category}</span>
                  </div>
                  <p className="guide-example">
                    {item.rule} — <em>“{sample}”</em>
                  </p>
                </div>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => {
                    onPickExample(sample);
                    onClose();
                  }}
                >
                  Use
                </button>
              </div>
            );
          })}
        </div>
      </div>
    </dialog>
  );
}
