"""Read PDF files and extract their text page by page using pypdf."""

from __future__ import annotations

import logging
from pathlib import Path

from pypdf import PasswordType, PdfReader
from pypdf.errors import DependencyError

from . import config
from .exceptions import (
    EmptyDocumentError,
    EncryptedPDFError,
    InvalidInputError,
    PDFReadError,
)

logger = logging.getLogger(__name__)


def validate_pdf_path(path: str | Path) -> Path:
    """Check that ``path`` points to a readable PDF file and return it resolved.

    The check covers existence, "is a regular file", the ``.pdf`` extension and
    the ``%PDF-`` signature at the start of the file.

    Raises:
        InvalidInputError: If any of those checks fails.
    """
    pdf_path = Path(path).expanduser()

    if not pdf_path.exists():
        raise InvalidInputError(f"Input file not found: {pdf_path}")
    if not pdf_path.is_file():
        raise InvalidInputError(f"Input path is not a file: {pdf_path}")
    if pdf_path.suffix.lower() != config.PDF_EXTENSION:
        raise InvalidInputError(
            f"Unsupported file type '{pdf_path.suffix or '(none)'}': "
            f"only {config.PDF_EXTENSION} files are supported."
        )

    try:
        with pdf_path.open("rb") as handle:
            header = handle.read(1024)
    except PermissionError as exc:
        raise InvalidInputError(
            f"Permission denied while reading: {pdf_path}"
        ) from exc
    except OSError as exc:
        raise InvalidInputError(f"Could not read {pdf_path}: {exc}") from exc

    if config.PDF_MAGIC not in header:
        raise InvalidInputError(
            f"'{pdf_path.name}' does not look like a valid PDF "
            "(missing the %PDF- header). The file may be corrupted or renamed."
        )
    return pdf_path.resolve()


def _open_reader(pdf_path: Path) -> PdfReader:
    """Open ``pdf_path`` with pypdf and decrypt it if it has an empty password."""
    try:
        reader = PdfReader(str(pdf_path))
    except PermissionError as exc:
        raise InvalidInputError(
            f"Permission denied while reading: {pdf_path}"
        ) from exc
    except Exception as exc:  # pypdf raises many different types on bad input
        logger.error("Could not parse %s: %s", pdf_path.name, exc)
        raise PDFReadError(
            f"Could not read '{pdf_path.name}': the PDF appears to be corrupted "
            f"or malformed ({exc})."
        ) from exc

    if reader.is_encrypted:
        try:
            result = reader.decrypt("")
        except DependencyError as exc:
            raise EncryptedPDFError(
                f"'{pdf_path.name}' is encrypted and needs the optional "
                "'cryptography' package to open (pip install cryptography), "
                "or remove the protection first."
            ) from exc
        except Exception as exc:
            raise PDFReadError(
                f"Could not decrypt '{pdf_path.name}': {exc}"
            ) from exc
        if result == PasswordType.NOT_DECRYPTED:
            raise EncryptedPDFError(
                f"'{pdf_path.name}' is password protected. Remove the password "
                "(for example by re-saving an unlocked copy) and try again."
            )
    return reader


def extract_pages(path: str | Path) -> list[str]:
    """Extract the text of every page, in original page order.

    Empty pages produce empty strings so page numbering is preserved. A page
    whose extraction fails is logged and treated as empty; if *every* page
    fails, an error is raised.

    Raises:
        InvalidInputError, EncryptedPDFError, PDFReadError: See their docs.
    """
    pdf_path = validate_pdf_path(path)
    reader = _open_reader(pdf_path)

    try:
        pages = list(reader.pages)
    except Exception as exc:
        raise PDFReadError(
            f"Could not read the page list of '{pdf_path.name}': {exc}"
        ) from exc

    texts: list[str] = []
    failed = 0
    for number, page in enumerate(pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception as exc:
            failed += 1
            logger.warning("Text extraction failed on page %d: %s", number, exc)
            text = ""
        if not text.strip():
            logger.info("Page %d has no extractable text.", number)
        texts.append(text)

    if pages and failed == len(pages):
        raise PDFReadError(
            f"Text extraction failed on all {len(pages)} pages of "
            f"'{pdf_path.name}'. The file may be corrupted."
        )
    logger.info("Read %d page(s) from %s", len(texts), pdf_path.name)
    return texts


def extract_text(path: str | Path) -> str:
    """Extract all text from a PDF as one string (pages separated by blank lines).

    Raises:
        EmptyDocumentError: If the PDF has no pages or no extractable text.
            This is typical for scanned documents, which need OCR.
    """
    pages = extract_pages(path)
    non_empty = [text for text in pages if text.strip()]
    if not non_empty:
        raise EmptyDocumentError(
            "No extractable text was found in this PDF. It is probably a scanned "
            "document made of images. OCR (optical character recognition) is "
            "required for such files, and it is outside the scope of this version."
        )
    logger.info("%d of %d page(s) contained text.", len(non_empty), len(pages))
    return "\n\n".join(text.strip() for text in non_empty)
