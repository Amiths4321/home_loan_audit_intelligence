from pathlib import Path
import re

import fitz  # PyMuPDF


OUTPUT_DIR = Path("data/processed/extracted_text")
MIN_TEXT_CHARACTERS = 50


def clean_text(text: str) -> str:
    """Normalize whitespace while preserving paragraph boundaries."""
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_pdf(pdf_path):
    """
    Extract text from a PDF.

    Returns metadata and extracted text. A low-text PDF is flagged
    for OCR review; it is not treated as a successfully read document.
    """
    pdf_path = Path(pdf_path)

    result = {
        "file_name": pdf_path.name,
        "file_path": str(pdf_path),
        "page_count": 0,
        "extracted_characters": 0,
        "document_status": "ERROR",
        "ocr_required": False,
        "error": None,
        "text": "",
    }

    if not pdf_path.exists():
        result["error"] = "File does not exist"
        return result

    if pdf_path.suffix.lower() != ".pdf":
        result["error"] = "File is not a PDF"
        return result

    try:
        page_texts = []

        with fitz.open(pdf_path) as document:
            if document.is_encrypted:
                result["document_status"] = "UNABLE_TO_READ"
                result["error"] = "PDF is encrypted or password protected"
                return result

            result["page_count"] = len(document)

            if len(document) == 0:
                result["document_status"] = "UNABLE_TO_READ"
                result["error"] = "PDF contains no pages"
                return result

            for page_number, page in enumerate(document, start=1):
                extracted = clean_text(page.get_text("text"))
                page_texts.append(
                    f"\n--- PAGE {page_number} ---\n{extracted}"
                )

        full_text = "\n".join(page_texts).strip()
        char_count = len(full_text)

        result["text"] = full_text
        result["extracted_characters"] = char_count

        if char_count < MIN_TEXT_CHARACTERS:
            result["document_status"] = "OCR_REQUIRED"
            result["ocr_required"] = True
        else:
            result["document_status"] = "TEXT_EXTRACTED"

        return result

    except Exception as exc:
        result["document_status"] = "ERROR"
        result["error"] = str(exc)
        return result


def process_pdf_folder(input_folder):
    """Process all PDFs in a folder and save extracted text and a manifest."""
    input_folder = Path(input_folder)

    if not input_folder.exists():
        raise FileNotFoundError(f"Folder not found: {input_folder}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    manifest = []

    for pdf_path in sorted(input_folder.glob("*.pdf")):
        result = extract_pdf(pdf_path)

        text_file = None
        if result["text"]:
            text_file = OUTPUT_DIR / f"{pdf_path.stem}.txt"
            text_file.write_text(result["text"], encoding="utf-8")

        manifest.append({
            "file_name": result["file_name"],
            "file_path": result["file_path"],
            "page_count": result["page_count"],
            "extracted_characters": result["extracted_characters"],
            "document_status": result["document_status"],
            "ocr_required": result["ocr_required"],
            "error": result["error"],
            "text_output_file": str(text_file) if text_file else None,
        })

        print(
            f"{result['file_name']}: "
            f"{result['document_status']} "
            f"({result['page_count']} pages)"
        )

    import pandas as pd

    manifest_df = pd.DataFrame(manifest)
    manifest_path = OUTPUT_DIR / "document_manifest.csv"
    manifest_df.to_csv(manifest_path, index=False)

    print(f"\nManifest saved to: {manifest_path}")
    print(f"PDFs processed: {len(manifest_df)}")

    return manifest_df


if __name__ == "__main__":
    process_pdf_folder("data/raw/documents")
