from __future__ import annotations

import unittest
from app.tool_registry import RETRIEVER, TOOL_CATALOG


class ToolRetrievalBenchmarkTests(unittest.TestCase):
    """Systematic evaluation harness for Hybrid BM25+RRF ToolRAG (Recall@5 across all 5 categories)."""

    CASES: list[tuple[str, set[str]]] = [
        # 1. Organize
        ("Combine my two uploaded PDFs into one", {"merge_pdfs"}),
        ("Split this PDF into separate files every 2 pages", {"split_pdf"}),
        ("Reorder the pages as 3, 1, 2", {"organize_pdf"}),
        ("Delete pages 2 and 4", {"remove_pages"}),
        ("I just want the last page of the document as the pdf", {"extract_pages"}),
        ("Rotate page 2 by 90 degrees", {"rotate_pdf"}),
        ("Insert pages from the extra PDF after page 1", {"add_pages"}),
        ("Reverse the page order", {"reverse_pages"}),
        ("Duplicate page 1 twice", {"duplicate_pages"}),
        # 2. Optimize
        ("Compress this PDF to smallest file size", {"compress_pdf"}),
        ("Repair this corrupted PDF", {"repair_pdf"}),
        ("Run OCR so this scanned PDF becomes searchable", {"ocr_pdf"}),
        ("Flatten all form fields and annotations", {"flatten_pdf"}),
        ("Detect and remove blank pages", {"remove_blank_pages"}),
        ("Convert PDF to grayscale black and white", {"pdf_to_grayscale"}),
        # 3. Convert from PDF
        ("Convert this PDF to a Word docx document", {"pdf_to_word"}),
        ("Extract tables from this PDF into Excel xlsx", {"pdf_to_excel"}),
        ("Turn this PDF into PowerPoint slides", {"pdf_to_powerpoint"}),
        ("Export all pages as JPG images", {"pdf_to_jpg"}),
        ("Convert pages 1-3 to PNG", {"pdf_to_png"}),
        ("Export PDF to HTML webpage", {"pdf_to_html"}),
        ("Extract plain text to a txt file", {"pdf_to_text"}),
        ("Convert this PDF to Markdown", {"pdf_to_markdown"}),
        ("Convert to archival PDF/A format", {"pdf_to_pdfa"}),
        # 3b. Convert to PDF
        ("Convert my uploaded Word docx into a PDF", {"word_to_pdf"}),
        ("Convert my Excel spreadsheet into PDF", {"excel_to_pdf"}),
        ("Convert PowerPoint pptx to PDF", {"powerpoint_to_pdf"}),
        ("Combine uploaded JPG images into an A4 PDF", {"images_to_pdf"}),
        ("Convert uploaded HTML file to PDF", {"html_to_pdf"}),
        ("Clean up scanned camera photos into PDF", {"scan_to_pdf"}),
        # 4. Edit
        ("Replace Draft with Final across the PDF", {"edit_pdf"}),
        ("Add page numbers at the bottom right", {"add_page_numbers"}),
        ("Add a CONFIDENTIAL diagonal watermark", {"add_watermark"}),
        ("Crop 15mm margins from all pages", {"crop_pdf"}),
        ("Add a footer saying Internal Use Only", {"add_header_footer"}),
        ("Add my visual signature on the last page", {"sign_pdf"}),
        ("Stamp APPROVED in green on page 1", {"stamp_pdf"}),
        ("Highlight every occurrence of deadline", {"highlight_pdf"}),
        ("Permanently redact all email addresses", {"redact_pdf"}),
        # 5. Security
        ("Password protect this PDF with secret123", {"protect_pdf"}),
        ("Unlock this PDF with password secret123", {"unlock_pdf"}),
        ("Digitally sign with an X.509 certificate", {"digital_sign_pdf"}),
        ("Strip all document metadata", {"metadata_editor"}),
        ("Run a security check on this PDF", {"security_check"}),
        # Multi-step compound prompt
        (
            "Remove blank pages, convert to grayscale, and export as markdown",
            {"remove_blank_pages", "pdf_to_grayscale", "pdf_to_markdown"},
        ),
        (
            "I want to print only the annexure A, get those pages as a pdf seperately. also encrypt the file using my password 29092005",
            {"extract_pages", "protect_pdf"},
        ),
        (
            "only get me the annexure A page in the pdf remove the rest",
            {"extract_pages"},
        ),
    ]

    def test_catalog_count_and_recall_at_k(self) -> None:
        self.assertEqual(len(TOOL_CATALOG), 44)
        hits = 0
        total = len(self.CASES)
        misses: list[tuple[str, set[str], list[str]]] = []

        for prompt, expected in self.CASES:
            has_extra_pdfs = "extra" in prompt.lower() or "two uploaded pdfs" in prompt.lower()
            has_images = "images" in prompt.lower() or "photos" in prompt.lower()
            office_exts = set()
            if "word docx" in prompt.lower() and "into a pdf" in prompt.lower():
                office_exts.add(".docx")
            if "excel spreadsheet" in prompt.lower():
                office_exts.add(".xlsx")
            if "powerpoint pptx" in prompt.lower():
                office_exts.add(".pptx")
            if "uploaded html" in prompt.lower():
                office_exts.add(".html")

            retrieved = RETRIEVER.retrieve(
                prompt,
                top_k=5,
                has_extra_pdfs=has_extra_pdfs,
                has_images=has_images,
                has_office_exts=office_exts,
            )
            names = [t.name for t in retrieved]
            if expected.issubset(set(names)):
                hits += 1
            else:
                misses.append((prompt, expected, names))

        recall = hits / total
        self.assertEqual(misses, [], f"Retrieval misses (Recall={recall:.2%}): {misses}")


if __name__ == "__main__":
    unittest.main()
