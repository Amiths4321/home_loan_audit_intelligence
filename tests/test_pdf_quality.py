"""PDF quality assessment on fictional, generated PDFs."""
import io

import fitz
import pytest
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

from src.documents import pdf_quality as q

STY = getSampleStyleSheet()["Normal"]
LONG = "The borrower agrees to repay the sanctioned facility in equated monthly instalments as scheduled. " * 2


def pdf(pages, grid=False):
    buf, story = io.BytesIO(), []
    for i, items in enumerate(pages):
        for it in items:
            if isinstance(it, list):
                t = Table(it)
                if grid:
                    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, (0, 0, 0))]))
                story.append(t)
            else:
                story.append(Paragraph(it, STY))
        if i < len(pages) - 1:
            story.append(PageBreak())
    SimpleDocTemplate(buf, pagesize=A4).build(story)
    return buf.getvalue()


def test_readable_digital_pdf_keeps_hash_and_scores_well():
    data = pdf([[LONG + " Page 1 of 2"], [LONG + " Page 2 of 2 different words here"]])
    r = q.assess_pdf(data)
    assert r.status == "OK" and r.verdict == "READABLE" and r.page_count == 2
    assert r.sha256 == q.sha256_bytes(data) and r.size_bytes == len(data)
    assert r.readability > 0.8 and not r.missing_pages and r.usable_as_evidence


def test_corrupted_and_non_pdf_and_empty_are_rejected_not_verified():
    good = pdf([[LONG]])
    assert q.assess_pdf(b"").status == "EMPTY"
    assert q.assess_pdf(b"hello world").status == "NOT_A_PDF"
    broken = q.assess_pdf(good[: len(good) // 3])
    assert broken.status in {"CORRUPT", "OK"}  # truncated files may be partly recoverable
    if broken.status == "OK":
        assert broken.page_count <= 1
    junk = q.assess_pdf(b"%PDF-1.7\n" + b"\x00\x01garbage" * 50)
    assert junk.status == "CORRUPT" and not junk.usable_as_evidence


def test_missing_page_detected_from_footers():
    data = pdf([[LONG + " Page 1 of 3"], [LONG + " other text Page 3 of 3"]])
    r = q.assess_pdf(data)
    assert r.missing_pages == (2,) and not r.usable_as_evidence
    assert any("missing" in p for p in r.problems)


def test_short_document_against_declared_total():
    r = q.assess_pdf(pdf([[LONG + " Page 1 of 4"]]))
    assert r.missing_pages == (2, 3, 4)


def test_blank_page_gives_partial():
    r = q.assess_pdf(pdf([[LONG], ["."], [LONG + " second distinct page text"]]))
    assert r.verdict == "PARTIAL" and r.pages[1].kind == "BLANK"


def test_scanned_image_page_needs_ocr():
    doc = fitz.open()
    page = doc.new_page()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 200, 200), False)
    pix.clear_with(255)
    page.insert_image(page.rect, pixmap=pix)
    r = q.assess_pdf(doc.tobytes())
    assert r.verdict == "NEEDS_OCR" and r.pages[0].has_images and r.pages[0].kind == "NEEDS_OCR"


def test_garbled_text_layer_is_unreadable():
    garbage = " ".join(["#$%^&*()@!" ] * 30)
    r = q.assess_pdf(pdf([[garbage]]))
    assert r.pages[0].kind == "UNREADABLE" and r.verdict == "UNREADABLE" and not r.usable_as_evidence


def test_duplicate_pages_and_duplicate_documents():
    data = pdf([[LONG], [LONG]])
    r = q.assess_pdf(data)
    assert r.duplicate_pages == ((2, 1),)
    assert q.find_duplicate_documents({"a.pdf": data, "b.pdf": data, "c.pdf": pdf([[LONG + " x"]])}) == [["a.pdf", "b.pdf"]]


def test_encrypted_pdf_flagged():
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), LONG[:50])
    data = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="o")
    r = q.assess_pdf(data)
    assert r.status == "ENCRYPTED" and not r.usable_as_evidence


def test_table_extraction_with_coordinates():
    data = pdf([[[["Role", "Name", "Capacity"], ["Borrower", "Aarav Mehta", "Individual"]]]], grid=True)
    tables = q.extract_tables(data, 1)
    assert tables and tables[0]["rows"][1][1] == "Aarav Mehta" and len(tables[0]["bbox"]) == 4
    assert q.assess_pdf(data).pages[0].tables == 1
    words = q.extract_words_with_coordinates(data, 1)
    assert any(w["text"] == "Aarav" and len(w["bbox"]) == 4 for w in words)
    with pytest.raises(ValueError):
        q.extract_tables(data, 5)


def test_assessment_does_not_alter_input():
    data = pdf([[LONG]])
    copy = bytes(data)
    q.assess_pdf(data)
    assert data == copy
