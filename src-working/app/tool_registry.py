from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

import numpy as np
from rank_bm25 import BM25Okapi

from app.config import EMBED_MODEL_NAME, FASTEMBED_CACHE_DIR


@dataclass(frozen=True)
class ToolSpec:
    name: str
    category: str
    schema: str
    rule: str
    keywords: tuple[str, ...]
    examples: tuple[str, ...]
    siblings: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()


TOOL_CATALOG: tuple[ToolSpec, ...] = (
    # 1. Organize PDF
    ToolSpec(
        name="merge_pdfs",
        category="organize",
        schema='{"order":"all"}',
        rule="Combine primary PDF and uploaded extra PDF files into one merged PDF document.",
        keywords=("merge", "combine", "join", "concatenate", "unite", "multiple pdfs", "append pdfs"),
        examples=('"merge all uploaded pdfs"->[{"tool":"merge_pdfs","params":{"order":"all"}}]',),
        siblings=("add_pages",),
    ),
    ToolSpec(
        name="split_pdf",
        category="organize",
        schema='{"mode":"each_page"|"every_n"|"ranges","every_n":1,"ranges":"1-2;3-4"}',
        rule="Divide one PDF into multiple separate PDF files (by page, every N pages, or ranges).",
        keywords=("split", "divide", "separate", "break", "chunk", "burst", "every n pages", "multiple files"),
        examples=('"split every 2 pages"->[{"tool":"split_pdf","params":{"mode":"every_n","every_n":2}}]',),
        siblings=("extract_pages",),
    ),
    ToolSpec(
        name="organize_pdf",
        category="organize",
        schema='{"order":[3,1,2]}',
        rule="Reorder PDF pages into a new explicit page sequence.",
        keywords=("organize", "reorder", "rearrange", "sort", "move page", "swap pages", "page sequence"),
        examples=('"reorder pages 3, 1, 2"->[{"tool":"organize_pdf","params":{"order":[3,1,2]}}]',),
        aliases=("reorder_pages",),
        siblings=("reverse_pages",),
    ),
    ToolSpec(
        name="remove_pages",
        category="organize",
        schema='{"pages":[2,3]|"odd"|"even"}',
        rule="Delete specific pages from the PDF and keep the rest.",
        keywords=("remove pages", "delete pages", "drop pages", "omit pages", "cut pages"),
        examples=('"delete page 2 and 4"->[{"tool":"remove_pages","params":{"pages":[2,4]}}]',),
        siblings=("extract_pages", "remove_blank_pages"),
    ),
    ToolSpec(
        name="extract_pages",
        category="organize",
        schema='{"pages":[7]|"odd"|"even"}',
        rule="Keep or extract only specific pages (or odd/even/last pages) into a separate PDF, dropping all other pages.",
        keywords=("extract pages", "keep only", "only want", "just want", "last page", "first page", "odd numbered", "even numbered", "separate pdf", "print only"),
        examples=(
            '"just want last page"(7p,last=7)->[{"tool":"extract_pages","params":{"pages":[7]}}]',
            '"keep odd numbered pages"->[{"tool":"extract_pages","params":{"pages":"odd"}}]',
        ),
        aliases=("keep_pages",),
        siblings=("remove_pages", "split_pdf"),
    ),
    ToolSpec(
        name="rotate_pdf",
        category="organize",
        schema='{"angle":90,"pages":"all"}',
        rule="Rotate PDF pages clockwise or counterclockwise by 90, 180, or 270 degrees.",
        keywords=("rotate", "turn", "orientation", "clockwise", "90 degrees", "180", "270", "upside down"),
        examples=('"rotate page 2 by 90 degrees"->[{"tool":"rotate_pdf","params":{"angle":90,"pages":"2"}}]',),
    ),
    ToolSpec(
        name="add_pages",
        category="organize",
        schema='{"pages":"all","insert_at":2}',
        rule="Insert pages from another uploaded extra PDF at a specific page position.",
        keywords=("add pages", "insert pages", "inject", "from another pdf", "extra pdf", "append at"),
        examples=('"insert extra pdf after page 2"->[{"tool":"add_pages","params":{"pages":"all","insert_at":3}}]',),
        siblings=("merge_pdfs",),
    ),
    ToolSpec(
        name="reverse_pages",
        category="organize",
        schema="{}",
        rule="Reverse the order of all pages in the PDF from last to first.",
        keywords=("reverse page order", "backwards", "flip order", "invert order", "last to first"),
        examples=('"reverse page order"->[{"tool":"reverse_pages","params":{}}]',),
        siblings=("organize_pdf",),
    ),
    ToolSpec(
        name="duplicate_pages",
        category="organize",
        schema='{"pages":[1],"copies":1}',
        rule="Duplicate selected PDF pages one or more extra times.",
        keywords=("duplicate page", "copy page", "repeat page", "clone page"),
        examples=('"duplicate page 1 twice"->[{"tool":"duplicate_pages","params":{"pages":[1],"copies":2}}]',),
    ),
    # 2. Optimize PDF
    ToolSpec(
        name="compress_pdf",
        category="optimize",
        schema='{"preset":"extreme"|"balanced"|"high_quality"}',
        rule="Compress PDF to reduce file size using extreme, balanced, or high_quality tradeoff.",
        keywords=("compress", "reduce file size", "shrink", "smaller size", "optimize size", "lightweight", "email size"),
        examples=('"compress to smallest size"->[{"tool":"compress_pdf","params":{"preset":"extreme"}}]',),
    ),
    ToolSpec(
        name="repair_pdf",
        category="optimize",
        schema="{}",
        rule="Repair and rebuild corrupted or damaged PDF structure.",
        keywords=("repair", "fix corrupted", "corrupt pdf", "broken pdf", "damaged pdf", "recover pdf"),
        examples=('"repair this corrupted pdf"->[{"tool":"repair_pdf","params":{}}]',),
    ),
    ToolSpec(
        name="ocr_pdf",
        category="optimize",
        schema='{"force":false,"dpi":200}',
        rule="Run OCR text recognition on scanned PDF pages to make the PDF searchable.",
        keywords=("ocr", "searchable pdf", "scanned pdf", "recognize text", "optical character recognition"),
        examples=('"make scanned pdf searchable with ocr"->[{"tool":"ocr_pdf","params":{"force":false}}]',),
    ),
    ToolSpec(
        name="flatten_pdf",
        category="optimize",
        schema="{}",
        rule="Flatten interactive PDF form fields and annotations into static non-editable content.",
        keywords=("flatten", "bake", "form fields", "annotations", "lock fields", "static pdf"),
        examples=('"flatten forms and annotations"->[{"tool":"flatten_pdf","params":{}}]',),
    ),
    ToolSpec(
        name="remove_blank_pages",
        category="optimize",
        schema='{"threshold":0.995}',
        rule="Automatically detect and remove blank or empty white pages from the PDF.",
        keywords=("blank pages", "empty pages", "white pages", "detect blank", "remove blank"),
        examples=('"detect and remove blank pages"->[{"tool":"remove_blank_pages","params":{}}]',),
        siblings=("remove_pages",),
    ),
    ToolSpec(
        name="pdf_to_grayscale",
        category="optimize",
        schema='{"dpi":150}',
        rule="Convert PDF pages from color to grayscale or black and white.",
        keywords=("grayscale", "greyscale", "black and white", "b&w", "monochrome", "remove color"),
        examples=('"convert pdf to grayscale"->[{"tool":"pdf_to_grayscale","params":{"dpi":150}}]',),
    ),
    # 3. Convert PDF (from PDF)
    ToolSpec(
        name="pdf_to_word",
        category="convert",
        schema="{}",
        rule="Convert PDF into an editable Microsoft Word (.doc / .docx) document.",
        keywords=("pdf to word", "docx", "doc version", "word version", "word document", "export word", "get doc"),
        examples=('"get a doc version of this pdf"->[{"tool":"pdf_to_word","params":{}}]',),
        siblings=("word_to_pdf",),
    ),
    ToolSpec(
        name="pdf_to_excel",
        category="convert",
        schema="{}",
        rule="Extract tables and data from PDF into a Microsoft Excel (.xlsx) spreadsheet.",
        keywords=("pdf to excel", "xlsx", "xls", "spreadsheet", "extract tables to excel"),
        examples=('"extract tables to excel"->[{"tool":"pdf_to_excel","params":{}}]',),
        siblings=("excel_to_pdf",),
    ),
    ToolSpec(
        name="pdf_to_powerpoint",
        category="convert",
        schema='{"dpi":160}',
        rule="Convert PDF pages into a PowerPoint (.pptx) slide presentation.",
        keywords=("pdf to powerpoint", "pptx", "ppt", "slides", "presentation"),
        examples=('"convert pdf to powerpoint"->[{"tool":"pdf_to_powerpoint","params":{}}]',),
        siblings=("powerpoint_to_pdf",),
    ),
    ToolSpec(
        name="pdf_to_jpg",
        category="convert",
        schema='{"pages":"all","dpi":150,"quality":88}',
        rule="Convert PDF pages into JPG / JPEG images and a ZIP archive.",
        keywords=("pdf to jpg", "pdf to jpeg", "export jpg", "jpeg images"),
        examples=('"convert pages 1-2 to jpg"->[{"tool":"pdf_to_jpg","params":{"pages":"1-2","dpi":150}}]',),
        siblings=("pdf_to_png", "images_to_pdf"),
    ),
    ToolSpec(
        name="pdf_to_png",
        category="convert",
        schema='{"pages":"all","dpi":150}',
        rule="Convert PDF pages into lossless PNG images and a ZIP archive.",
        keywords=("pdf to png", "export png", "png images", "lossless images"),
        examples=('"export all pages as png"->[{"tool":"pdf_to_png","params":{"pages":"all","dpi":150}}]',),
        aliases=("pdf_to_images",),
        siblings=("pdf_to_jpg", "images_to_pdf"),
    ),
    ToolSpec(
        name="pdf_to_html",
        category="convert",
        schema="{}",
        rule="Convert PDF pages into an HTML web page.",
        keywords=("pdf to html", "html webpage", "export html"),
        examples=('"convert pdf to html"->[{"tool":"pdf_to_html","params":{}}]',),
        siblings=("html_to_pdf",),
    ),
    ToolSpec(
        name="pdf_to_text",
        category="convert",
        schema="{}",
        rule="Extract plain UTF-8 text (.txt) from PDF.",
        keywords=("pdf to text", "txt file", "plain text", "extract text"),
        examples=('"extract plain text to txt"->[{"tool":"pdf_to_text","params":{}}]',),
        siblings=("pdf_to_markdown",),
    ),
    ToolSpec(
        name="pdf_to_markdown",
        category="convert",
        schema="{}",
        rule="Convert PDF into structured Markdown (.md) text.",
        keywords=("pdf to markdown", "md file", "markdown"),
        examples=('"convert pdf to markdown"->[{"tool":"pdf_to_markdown","params":{}}]',),
        siblings=("pdf_to_text",),
    ),
    ToolSpec(
        name="pdf_to_pdfa",
        category="convert",
        schema='{"level":2}',
        rule="Convert PDF to long-term archival PDF/A-2b format.",
        keywords=("pdf/a", "pdfa", "archival pdf", "iso 19005"),
        examples=('"convert to archival pdf/a"->[{"tool":"pdf_to_pdfa","params":{"level":2}}]',),
    ),
    # 3b. Convert to PDF
    ToolSpec(
        name="word_to_pdf",
        category="convert",
        schema='{"filename":""}',
        rule="Convert an uploaded Microsoft Word (.doc / .docx) file into a PDF.",
        keywords=("word to pdf", "docx to pdf", "doc to pdf", "convert uploaded word"),
        examples=('"convert uploaded word doc to pdf"->[{"tool":"word_to_pdf","params":{}}]',),
        siblings=("pdf_to_word",),
    ),
    ToolSpec(
        name="excel_to_pdf",
        category="convert",
        schema='{"filename":""}',
        rule="Convert an uploaded Excel (.xls / .xlsx) spreadsheet into a PDF.",
        keywords=("excel to pdf", "xlsx to pdf", "xls to pdf", "spreadsheet to pdf"),
        examples=('"convert uploaded excel to pdf"->[{"tool":"excel_to_pdf","params":{}}]',),
        siblings=("pdf_to_excel",),
    ),
    ToolSpec(
        name="powerpoint_to_pdf",
        category="convert",
        schema='{"filename":""}',
        rule="Convert an uploaded PowerPoint (.ppt / .pptx) presentation into a PDF.",
        keywords=("powerpoint to pdf", "pptx to pdf", "ppt to pdf", "slides to pdf"),
        examples=('"convert uploaded pptx to pdf"->[{"tool":"powerpoint_to_pdf","params":{}}]',),
        siblings=("pdf_to_powerpoint",),
    ),
    ToolSpec(
        name="images_to_pdf",
        category="convert",
        schema='{"source":"uploaded"|"generated"|"all","page_size":"fit"|"A4"|"Letter"}',
        rule="Combine uploaded or exported JPG / PNG images into a PDF document.",
        keywords=("jpg to pdf", "png to pdf", "images to pdf", "combine images", "photos to pdf"),
        examples=('"combine uploaded images into A4 pdf"->[{"tool":"images_to_pdf","params":{"source":"uploaded","page_size":"A4"}}]',),
        aliases=("jpg_to_pdf", "png_to_pdf"),
        siblings=("scan_to_pdf", "pdf_to_jpg"),
    ),
    ToolSpec(
        name="html_to_pdf",
        category="convert",
        schema='{"html":""}',
        rule="Convert an uploaded HTML file or HTML markup into a PDF.",
        keywords=("html to pdf", "webpage to pdf", "convert uploaded html"),
        examples=('"convert uploaded html to pdf"->[{"tool":"html_to_pdf","params":{}}]',),
        siblings=("pdf_to_html",),
    ),
    ToolSpec(
        name="scan_to_pdf",
        category="convert",
        schema='{"page_size":"A4","grayscale":true}',
        rule="Clean up and enhance contrast of scanned camera photos and assemble them into a PDF.",
        keywords=("scan to pdf", "enhance scan", "document scan", "camera photos to pdf"),
        examples=('"clean up scanned photos into pdf"->[{"tool":"scan_to_pdf","params":{"page_size":"A4","grayscale":true}}]',),
        siblings=("images_to_pdf", "ocr_pdf"),
    ),
    # 4. Edit PDF
    ToolSpec(
        name="edit_pdf",
        category="edit",
        schema='{"find_text":"old","replace_text":"new"}',
        rule="Modify, change, correct, or replace existing text/dates/names in the PDF, or insert new text.",
        keywords=("edit pdf", "replace text", "change text", "correct date", "fix typo", "amend text", "update value", "modify content", "insert text"),
        examples=(
            '"replace Draft with Final"->[{"tool":"edit_pdf","params":{"find_text":"Draft","replace_text":"Final"}}]',
            '"change date 07/12/2026 to 11/12/2026"->[{"tool":"edit_pdf","params":{"find_text":"07/12/2026","replace_text":"11/12/2026"}}]',
        ),
        siblings=("redact_pdf",),
    ),
    ToolSpec(
        name="add_page_numbers",
        category="edit",
        schema='{"position":"bottom-center","start_number":1,"format":"Page {n} of {total}"}',
        rule="Add page numbering across PDF pages.",
        keywords=("add page numbers", "number pages", "pagination", "page numbering"),
        examples=('"add page numbers at bottom right"->[{"tool":"add_page_numbers","params":{"position":"bottom-right"}}]',),
        siblings=("add_header_footer",),
    ),
    ToolSpec(
        name="add_watermark",
        category="edit",
        schema='{"text":"CONFIDENTIAL","opacity":0.22,"angle":45,"pages":"all"}',
        rule="Overlay a diagonal text or image watermark across PDF pages.",
        keywords=("add watermark", "diagonal watermark", "confidential overlay", "draft watermark"),
        examples=('"add CONFIDENTIAL watermark"->[{"tool":"add_watermark","params":{"text":"CONFIDENTIAL","opacity":0.22}}]',),
        siblings=("stamp_pdf",),
    ),
    ToolSpec(
        name="crop_pdf",
        category="edit",
        schema='{"margin_mm":12,"pages":"all"}',
        rule="Crop or trim PDF page margins by millimeters.",
        keywords=("crop pdf", "trim margins", "cut borders", "resize cropbox"),
        examples=('"crop 15mm margins from all pages"->[{"tool":"crop_pdf","params":{"margin_mm":15,"pages":"all"}}]',),
    ),
    ToolSpec(
        name="add_header_footer",
        category="edit",
        schema='{"header":"","footer":"","align":"center","pages":"all"}',
        rule="Add custom header and footer text to PDF pages.",
        keywords=("add header", "add footer", "header and footer", "running header"),
        examples=('"add footer Internal Use Only"->[{"tool":"add_header_footer","params":{"footer":"Internal Use Only"}}]',),
        siblings=("add_page_numbers",),
    ),
    ToolSpec(
        name="sign_pdf",
        category="edit",
        schema='{"signer_name":"Name","page":-1,"position":"bottom-right"}',
        rule="Add a visual signature box or signature image onto a PDF page.",
        keywords=("sign pdf", "visual signature", "autograph", "add signature"),
        examples=('"sign last page as Alex Rivera"->[{"tool":"sign_pdf","params":{"signer_name":"Alex Rivera","page":-1}}]',),
        siblings=("digital_sign_pdf",),
    ),
    ToolSpec(
        name="stamp_pdf",
        category="edit",
        schema='{"label":"APPROVED","color":"red","position":"top-right","pages":"all"}',
        rule="Add a custom rubber stamp badge (APPROVED, DRAFT, PAID, VOID) onto PDF pages.",
        keywords=("stamp pdf", "rubber stamp", "approved stamp", "badge"),
        examples=('"stamp APPROVED in green on page 1"->[{"tool":"stamp_pdf","params":{"label":"APPROVED","color":"green","pages":"1"}}]',),
        siblings=("add_watermark",),
    ),
    ToolSpec(
        name="highlight_pdf",
        category="edit",
        schema='{"text":"keyword","color":"yellow","pages":"all"}',
        rule="Search for matching text in the PDF and add colored highlight annotations.",
        keywords=("highlight text", "mark text", "yellow highlight", "annotate"),
        examples=('"highlight the word deadline"->[{"tool":"highlight_pdf","params":{"text":"deadline","color":"yellow"}}]',),
        siblings=("redact_pdf",),
    ),
    ToolSpec(
        name="redact_pdf",
        category="edit",
        schema='{"terms":["secret"],"patterns":["email"],"pages":"all"}',
        rule="Permanently redact and remove confidential text or PII patterns (emails, phones, SSNs).",
        keywords=("redact", "censor", "black out", "permanently remove sensitive", "pii", "redact emails"),
        examples=('"redact all emails and Salary"->[{"tool":"redact_pdf","params":{"terms":["Salary"],"patterns":["email"]}}]',),
        siblings=("highlight_pdf", "edit_pdf"),
    ),
    # 5. PDF Security
    ToolSpec(
        name="protect_pdf",
        category="security",
        schema='{"user_password":"secret","allow_print":true,"allow_copy":false}',
        rule="Encrypt and password-protect the PDF with AES-256.",
        keywords=("protect pdf", "encrypt", "password protect", "secure with password", "lock pdf"),
        examples=('"password protect with pass123"->[{"tool":"protect_pdf","params":{"user_password":"pass123"}}]',),
        siblings=("unlock_pdf",),
    ),
    ToolSpec(
        name="unlock_pdf",
        category="security",
        schema='{"password":"secret"}',
        rule="Unlock and remove password encryption from a PDF using its authorized password.",
        keywords=("unlock pdf", "decrypt", "remove password", "unprotect"),
        examples=('"unlock pdf using password pass123"->[{"tool":"unlock_pdf","params":{"password":"pass123"}}]',),
        siblings=("protect_pdf",),
    ),
    ToolSpec(
        name="digital_sign_pdf",
        category="security",
        schema='{"signer_name":"Name","reason":"Approval"}',
        rule="Cryptographically digitally sign the PDF with an X.509 certificate and SHA-256 PKCS#7 signature.",
        keywords=("digital signature", "digitally sign", "x509 certificate", "pkcs7", "cryptographic sign"),
        examples=('"digitally sign with certificate as Sam"->[{"tool":"digital_sign_pdf","params":{"signer_name":"Sam"}}]',),
        siblings=("sign_pdf",),
    ),
    ToolSpec(
        name="metadata_editor",
        category="security",
        schema='{"title":"","author":"","strip_all":false}',
        rule="Edit or strip PDF document metadata properties (title, author, subject, keywords).",
        keywords=("metadata editor", "strip metadata", "edit author", "document properties", "edit title"),
        examples=('"strip all metadata"->[{"tool":"metadata_editor","params":{"strip_all":true}}]',),
        siblings=("security_check",),
    ),
    ToolSpec(
        name="security_check",
        category="security",
        schema="{}",
        rule="Inspect PDF security properties (encryption, permissions, signatures, embedded JavaScript, metadata leaks).",
        keywords=("security check", "inspect security", "audit security", "check permissions", "check encryption"),
        examples=('"run a security check on this pdf"->[{"tool":"security_check","params":{}}]',),
        siblings=("metadata_editor",),
    ),
)

TOOL_BY_NAME: dict[str, ToolSpec] = {t.name: t for t in TOOL_CATALOG}
ALIAS_MAP: dict[str, str] = {}
for _t in TOOL_CATALOG:
    ALIAS_MAP[_t.name] = _t.name
    for _al in _t.aliases:
        ALIAS_MAP[_al] = _t.name


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _tool_document_text(spec: ToolSpec) -> str:
    return (
        f"{spec.name.replace('_', ' ')} ({spec.category}): {spec.rule} "
        f"Keywords: {', '.join(spec.keywords)}. Example: {' '.join(spec.examples)}"
    )


class HybridToolRetriever:
    """
    Pure Zero-Regex Hybrid Tool Retriever (ScaleMCP / ToolRAG):
    1. Dense Semantic Embeddings (local ONNX BAAI/bge-small-en-v1.5 via fastembed)
    2. Sparse Lexical BM25 (BM25Okapi)
    3. Reciprocal Rank Fusion (RRF) across full prompt and natural syntactic spans
    """

    def __init__(self, catalog: tuple[ToolSpec, ...] = TOOL_CATALOG) -> None:
        self.catalog = catalog
        self._corpus_tokens = [_tokenize(_tool_document_text(s)) for s in catalog]
        self._bm25 = BM25Okapi(self._corpus_tokens)
        self._embedder = None
        self._tool_matrix: np.ndarray | None = None

    def _ensure_embeddings(self) -> tuple[Any, np.ndarray]:
        if self._embedder is None or self._tool_matrix is None:
            from fastembed import TextEmbedding

            FASTEMBED_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            try:
                self._embedder = TextEmbedding(
                    model_name=EMBED_MODEL_NAME,
                    cache_dir=str(FASTEMBED_CACHE_DIR),
                    local_files_only=True,
                )
            except Exception:
                self._embedder = TextEmbedding(
                    model_name=EMBED_MODEL_NAME,
                    cache_dir=str(FASTEMBED_CACHE_DIR),
                )
            docs = [_tool_document_text(s) for s in self.catalog]
            vecs = np.array(list(self._embedder.embed(docs)), dtype=np.float32)
            norms = np.linalg.norm(vecs, axis=1, keepdims=True)
            self._tool_matrix = vecs / np.maximum(norms, 1e-9)
        return self._embedder, self._tool_matrix

    @staticmethod
    def _natural_spans(prompt: str) -> list[str]:
        """Light punctuation/conjunction sampling so multi-intent queries retrieve tools for every clause."""
        parts = [
            p.strip()
            for p in re.split(r"[.;,]|\b(?:and then|then|also|and)\b", prompt, flags=re.I)
            if p and len(p.strip()) >= 4
        ]
        spans = [prompt.strip()]
        if len(parts) > 1:
            spans.extend(parts[:5])
        return spans

    def retrieve(
        self,
        prompt: str,
        top_k: int = 5,
        has_extra_pdfs: bool = False,
        has_images: bool = False,
        has_office_exts: set[str] | None = None,
    ) -> list[ToolSpec]:
        embedder, tool_matrix = self._ensure_embeddings()
        spans = self._natural_spans(prompt)

        # Batch-embed all spans in one fast ONNX pass
        span_vecs = np.array(list(embedder.embed(spans)), dtype=np.float32)
        span_norms = np.linalg.norm(span_vecs, axis=1, keepdims=True)
        span_vecs = span_vecs / np.maximum(span_norms, 1e-9)

        rrf_scores: dict[str, float] = {spec.name: 0.0 for spec in self.catalog}
        span_top_hits: list[str] = []

        for idx, span in enumerate(spans):
            weight = 1.4 if idx == 0 else 1.0
            span_scores: dict[str, float] = {}

            # 1. Dense cosine similarity ranking
            sims = tool_matrix @ span_vecs[idx]
            dense_ranked = np.argsort(-sims)
            for rank, tool_idx in enumerate(dense_ranked[:12], 1):
                name = self.catalog[int(tool_idx)].name
                delta = (weight * 1.4) / (35.0 + rank)
                rrf_scores[name] += delta
                span_scores[name] = span_scores.get(name, 0.0) + delta

            # 2. Sparse BM25 ranking
            tokens = _tokenize(span)
            if tokens:
                bm25_raw = self._bm25.get_scores(tokens)
                bm25_ranked = sorted(
                    range(len(self.catalog)), key=lambda i: bm25_raw[i], reverse=True
                )
                for rank, tool_idx in enumerate(bm25_ranked[:10], 1):
                    if bm25_raw[tool_idx] > 0:
                        name = self.catalog[tool_idx].name
                        delta = weight / (45.0 + rank)
                        rrf_scores[name] += delta
                        span_scores[name] = span_scores.get(name, 0.0) + delta

            if idx > 0 and span_scores:
                best_span_tool = max(span_scores.items(), key=lambda kv: kv[1])[0]
                if best_span_tool not in span_top_hits:
                    span_top_hits.append(best_span_tool)

        # 3. Light session-state availability prior (no NLP regexes, purely which files exist in workspace)
        office = has_office_exts or set()
        if office & {".doc", ".docx"}:
            rrf_scores["word_to_pdf"] += 0.04
        if office & {".xls", ".xlsx"}:
            rrf_scores["excel_to_pdf"] += 0.04
        if office & {".ppt", ".pptx"}:
            rrf_scores["powerpoint_to_pdf"] += 0.04
        if office & {".html", ".htm"}:
            rrf_scores["html_to_pdf"] += 0.04
        if has_extra_pdfs:
            rrf_scores["merge_pdfs"] += 0.02
            rrf_scores["add_pages"] += 0.02
        if has_images:
            rrf_scores["images_to_pdf"] += 0.02
            rrf_scores["scan_to_pdf"] += 0.015

        ranked_specs = sorted(
            self.catalog, key=lambda s: rrf_scores[s.name], reverse=True
        )
        selected: list[ToolSpec] = []
        seen: set[str] = set()
        limit = max(top_k, min(6, len(spans) + 2))

        if ranked_specs:
            selected.append(ranked_specs[0])
            seen.add(ranked_specs[0].name)

        # Guarantee each syntactic sub-span's top hit is represented
        for name in span_top_hits:
            if name not in seen and len(selected) < limit:
                spec = TOOL_BY_NAME.get(name)
                if spec:
                    selected.append(spec)
                    seen.add(name)

        for spec in ranked_specs:
            if len(selected) >= limit:
                break
            if spec.name not in seen:
                selected.append(spec)
                seen.add(spec.name)

        return selected[:limit]


RETRIEVER = HybridToolRetriever()


# Physical PDF state-invariant phase ranks (Anthropic deterministic guardrail):
# Unlock (0) -> Source-to-PDF (1) -> Page Geometry/Selection (2) -> Visual/Text Edits (3)
# -> Compress/Export/Split (4) -> Metadata/Digital Signature/AES Encryption (5)
PHASE_RANK: dict[str, int] = {
    "unlock_pdf": 5,
    "word_to_pdf": 10,
    "excel_to_pdf": 10,
    "powerpoint_to_pdf": 10,
    "images_to_pdf": 10,
    "html_to_pdf": 10,
    "scan_to_pdf": 10,
    "merge_pdfs": 20,
    "add_pages": 21,
    "remove_blank_pages": 22,
    "extract_pages": 23,
    "remove_pages": 24,
    "organize_pdf": 25,
    "reverse_pages": 26,
    "duplicate_pages": 27,
    "rotate_pdf": 28,
    "crop_pdf": 29,
    "repair_pdf": 30,
    "ocr_pdf": 31,
    "edit_pdf": 32,
    "highlight_pdf": 33,
    "redact_pdf": 34,
    "pdf_to_grayscale": 35,
    "add_watermark": 36,
    "add_header_footer": 37,
    "add_page_numbers": 38,
    "stamp_pdf": 39,
    "sign_pdf": 40,
    "flatten_pdf": 41,
    "compress_pdf": 50,
    "pdf_to_pdfa": 52,
    "pdf_to_word": 55,
    "pdf_to_excel": 55,
    "pdf_to_powerpoint": 55,
    "pdf_to_html": 55,
    "pdf_to_text": 55,
    "pdf_to_markdown": 55,
    "pdf_to_jpg": 56,
    "pdf_to_png": 56,
    "split_pdf": 58,
    "metadata_editor": 70,
    "digital_sign_pdf": 75,
    "protect_pdf": 80,
    "security_check": 90,
}


def order_actions_by_dependencies(actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Enforce physical PDF execution invariants (e.g., edits before encryption/export)."""
    return [
        item
        for _, item in sorted(
            enumerate(actions),
            key=lambda pair: (PHASE_RANK.get(str(pair[1].get("tool", "")), 50), pair[0]),
        )
    ]


def build_react_system_prompt(tools: list[ToolSpec], has_pdf: bool = True) -> str:
    """Compact ReAct system prompt exposing Top-K retrieved PDF tools + read/search inspection tools."""
    lines = ["PDF ReAct agent. Output ONLY JSON array of tool calls."]
    if has_pdf:
        lines.extend(
            [
                "Inspect tools (use first if PDF text/pages unknown):",
                '- search_pdf:{"query":"str"}',
                '- read_page:{"page":1}',
                '- search_tools:{"query":"str"}',
            ]
        )
    else:
        lines.append('- search_tools:{"query":"str"}')

    lines.append("Action tools:")
    for t in tools:
        short_rule = t.rule.rstrip(".")[:72]
        lines.append(f"- {t.name}:{t.schema} ({short_rule})")
    if tools and tools[0].examples:
        lines.append(f"Ex:{tools[0].examples[0]}")
    return "\n".join(lines)
