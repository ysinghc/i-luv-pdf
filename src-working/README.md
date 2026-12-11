# Folio — AI PDF Workbench

A local web application powered by your hosted `qwen3.5-2b` model that lets you upload a PDF (or images), describe what you want done in natural language, preview the AI's planned actions, execute them, and inspect or **selectively revert** any individual change in a full audit trail.

## Supported AI Tools

- **Keep / extract pages (`keep_pages`)**: Keep only specific pages and drop the rest (e.g., `"I just want the last page of the document as the pdf"`, `"Keep only pages 1 and 3-5"`).
- **Remove pages (`remove_pages`)**: Delete specific page numbers or ranges (e.g., `"Remove pages 2 and 4-5"`).
- **Compress PDF (`compress_pdf`)**: Reduce file size using quality/size tradeoffs (`extreme`, `balanced`, `high_quality`, or explicit `dpi` and JPEG `quality`).
- **PDF to images (`pdf_to_images`)**: Export all or selected pages as `PNG` or `JPEG` at configurable DPI, with individual previews and a downloadable `.zip` bundle.
- **Images to PDF (`images_to_pdf`)**: Combine uploaded images or exported page images back into a PDF (`fit`, `A4`, or `Letter`).

## Prompting Guide

- **Want only certain pages?** Say *"I just want the last page as a PDF"* or *"Keep only pages 2-4"* -> plans `keep_pages`.
- **Want to delete certain pages?** Say *"Remove page 2"* or *"Delete pages 3 and 5"* -> plans `remove_pages`.
- **Want smaller file size?** Specify `"extreme"` (96 DPI / 45% JPEG), `"balanced"` (144 DPI / 72% JPEG), or `"high quality"` (200 DPI / 88% JPEG).
- **Want images or vice versa?** Ask *"Export pages 1-3 as PNG"* or *"Combine uploaded images into an A4 PDF"*.
- **Inspect logs:** Per-session LLM raw outputs and planned actions are recorded in `.data/sessions/<session_id>/llm_trace.jsonl`.

## Audit Trail & Per-Change Revert

Every executed tool call is recorded sequentially from the immutable original upload (`v0`). You can click **Revert** on **any individual step** (not just the latest one): the backend marks that change as reverted and deterministically replays the remaining active operations from `v0`, updating the live page previews, file size metrics, and downloadable outputs. You can also **Re-apply** any reverted change or **Reset all** back to the original upload.

## Quick Start

1. Create/activate the virtual environment and install dependencies:
   ```bash
   uv venv .venv
   uv pip install --python .venv/bin/python -r requirements.txt
   ```

2. (Optional) Copy `.env.example` to `.env` to customize the model URL, API key, or port:
   ```bash
   cp .env.example .env
   ```

3. Build the React frontend (already pre-built in `frontend/dist/`):
   ```bash
   cd frontend && npm install && npm run build && cd ..
   ```

4. Run the local server:
   ```bash
   ./run.sh
   ```
   Open `http://127.0.0.1:8080` in your browser (or run `cd frontend && npm run dev` for hot-reloading Vite dev mode on port `5173`).

## Running Tests

```bash
.venv/bin/python -m unittest discover -s tests -v
```
