"""Tests for audiobookify.pdf_reader."""

from __future__ import annotations

from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter

from audiobookify import pdf_reader
from audiobookify.exceptions import (
    EmptyDocumentError,
    EncryptedPDFError,
    InvalidInputError,
    PDFReadError,
)
from tests import build_pdf


@pytest.fixture
def text_pdf(tmp_path: Path) -> Path:
    return build_pdf(
        tmp_path / "book.pdf",
        [["First page line one.", "First page line two."], ["Second page text."]],
    )


def test_extract_pages_keeps_order(text_pdf: Path) -> None:
    pages = pdf_reader.extract_pages(text_pdf)
    assert len(pages) == 2
    assert "First page line one." in pages[0]
    assert "Second page text." in pages[1]


def test_extract_text_joins_pages_in_order(text_pdf: Path) -> None:
    text = pdf_reader.extract_text(text_pdf)
    assert text.index("First page") < text.index("Second page")


def test_empty_page_in_middle_does_not_crash(tmp_path: Path) -> None:
    pdf = build_pdf(tmp_path / "gap.pdf", [["Alpha."], [], ["Omega."]])
    pages = pdf_reader.extract_pages(pdf)
    assert len(pages) == 3
    assert pages[1].strip() == ""
    text = pdf_reader.extract_text(pdf)
    assert "Alpha." in text and "Omega." in text


def test_document_with_only_empty_pages_raises(tmp_path: Path) -> None:
    pdf = build_pdf(tmp_path / "blank.pdf", [[], []])
    with pytest.raises(EmptyDocumentError, match="OCR"):
        pdf_reader.extract_text(pdf)


def test_pdf_with_zero_pages_raises_empty_document(tmp_path: Path) -> None:
    writer = PdfWriter()
    target = tmp_path / "zero.pdf"
    with target.open("wb") as handle:
        writer.write(handle)
    with pytest.raises(EmptyDocumentError):
        pdf_reader.extract_text(target)


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(InvalidInputError, match="not found"):
        pdf_reader.validate_pdf_path(tmp_path / "nope.pdf")


def test_directory_is_rejected(tmp_path: Path) -> None:
    folder = tmp_path / "folder.pdf"
    folder.mkdir()
    with pytest.raises(InvalidInputError, match="not a file"):
        pdf_reader.validate_pdf_path(folder)


def test_wrong_extension(tmp_path: Path) -> None:
    other = tmp_path / "notes.txt"
    other.write_text("hello")
    with pytest.raises(InvalidInputError, match="Unsupported file type"):
        pdf_reader.validate_pdf_path(other)


def test_uppercase_extension_is_accepted(text_pdf: Path, tmp_path: Path) -> None:
    upper = tmp_path / "BOOK.PDF"
    upper.write_bytes(text_pdf.read_bytes())
    assert pdf_reader.validate_pdf_path(upper) == upper.resolve()


def test_fake_pdf_without_header_is_rejected(tmp_path: Path) -> None:
    fake = tmp_path / "fake.pdf"
    fake.write_text("this is not a pdf at all")
    with pytest.raises(InvalidInputError, match="valid PDF"):
        pdf_reader.extract_pages(fake)


def test_truncated_pdf_gives_read_error(tmp_path: Path) -> None:
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4\n1 0 obj\n<< /Broken")
    with pytest.raises(PDFReadError):
        pdf_reader.extract_pages(broken)


def test_encrypted_pdf_with_password_raises(tmp_path: Path, text_pdf: Path) -> None:
    pytest.importorskip("cryptography")
    writer = PdfWriter(clone_from=PdfReader(str(text_pdf)))
    writer.encrypt("secret")
    locked = tmp_path / "locked.pdf"
    with locked.open("wb") as handle:
        writer.write(handle)
    with pytest.raises(EncryptedPDFError, match="password"):
        pdf_reader.extract_pages(locked)


def test_page_extraction_failure_is_logged_and_skipped(
    text_pdf: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    original = pdf_reader.PdfReader

    class FlakyReader:
        def __init__(self, path: str) -> None:
            self._reader = original(path)
            self.is_encrypted = False
            pages = list(self._reader.pages)

            def boom() -> str:
                raise ValueError("bad content stream")

            pages[0].extract_text = boom  # type: ignore[method-assign]
            self.pages = pages

    monkeypatch.setattr(pdf_reader, "PdfReader", FlakyReader)
    with caplog.at_level("WARNING"):
        pages = pdf_reader.extract_pages(text_pdf)
    assert pages[0] == ""
    assert "Second page text." in pages[1]
    assert "page 1" in caplog.text


def test_all_pages_failing_raises(text_pdf: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class AllBad:
        is_encrypted = False

        def __init__(self, path: str) -> None:
            class Page:
                def extract_text(self) -> str:
                    raise ValueError("nope")

            self.pages = [Page(), Page()]

    monkeypatch.setattr(pdf_reader, "PdfReader", AllBad)
    with pytest.raises(PDFReadError, match="all 2 pages"):
        pdf_reader.extract_pages(text_pdf)
