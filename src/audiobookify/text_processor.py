"""Clean extracted text and split it into chunks that are safe for gTTS."""

from __future__ import annotations

import logging
import re
import unicodedata

from . import config
from .exceptions import TextProcessingError

logger = logging.getLogger(__name__)

# Characters removed because they are invisible or unreadable aloud.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_HYPHEN_LINEBREAK = re.compile(r"([a-z])-\n([a-z])")
_SPACES = re.compile(r"[ \t\u00a0]+")
# Typographic ligatures that PDFs often contain; replaced by plain letters.
_LIGATURES = {
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl",
    "\ufb03": "ffi", "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st",
}
_PARAGRAPH_BREAK = re.compile(r"\n\s*\n+")
# Split after . ! ? or an ellipsis (optionally followed by a closing quote or
# bracket) when whitespace follows. "3.14" is not split because no space follows.
_SENTENCE_BREAK = re.compile(
    r"(?<=[.!?\u2026])\s+|(?<=[.!?\u2026][\"'\u201d\u2019)\]])\s+"
)


def normalize_text(text: str) -> str:
    """Normalize raw PDF text without destroying meaningful punctuation.

    Steps: Unicode NFC normalisation, replacement of typographic ligatures with
    plain letters (punctuation such as curly quotes, dashes and the ellipsis
    character is left untouched), removal of control characters and soft
    hyphens, re-joining of
    words hyphenated across line breaks, joining of hard-wrapped lines into
    paragraphs, and collapsing of repeated whitespace. Paragraph breaks
    (blank lines) are preserved as a single blank line.
    """
    text = unicodedata.normalize("NFC", text)
    for ligature, letters in _LIGATURES.items():
        text = text.replace(ligature, letters)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00ad", "")
    text = _CONTROL_CHARS.sub("", text)
    text = _HYPHEN_LINEBREAK.sub(r"\1\2", text)

    paragraphs: list[str] = []
    for block in _PARAGRAPH_BREAK.split(text):
        # A single newline inside a paragraph is just a wrapped line.
        flat = _SPACES.sub(" ", block.replace("\n", " ")).strip()
        if flat:
            paragraphs.append(flat)
    return "\n\n".join(paragraphs)


def is_speakable(text: str) -> bool:
    """Return True if ``text`` contains at least one letter or digit."""
    return any(char.isalnum() for char in text)


def _hard_split(word: str, limit: int) -> list[str]:
    """Split a single over-long token into pieces of at most ``limit`` characters."""
    return [word[i : i + limit] for i in range(0, len(word), limit)]


def _split_long_sentence(sentence: str, limit: int) -> list[str]:
    """Split a sentence longer than ``limit`` at word boundaries."""
    pieces: list[str] = []
    current = ""
    for word in sentence.split():
        if len(word) > limit:
            if current:
                pieces.append(current)
                current = ""
            pieces.extend(_hard_split(word, limit))
            continue
        candidate = f"{current} {word}" if current else word
        if len(candidate) <= limit:
            current = candidate
        else:
            pieces.append(current)
            current = word
    if current:
        pieces.append(current)
    return pieces


def _split_paragraph(paragraph: str, limit: int) -> list[str]:
    """Split one paragraph into units of at most ``limit`` characters.

    Sentences are kept together where possible and packed greedily.
    """
    if len(paragraph) <= limit:
        return [paragraph]

    units: list[str] = []
    current = ""
    for sentence in _SENTENCE_BREAK.split(paragraph):
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(sentence) > limit:
            if current:
                units.append(current)
                current = ""
            units.extend(_split_long_sentence(sentence, limit))
            continue
        candidate = f"{current} {sentence}" if current else sentence
        if len(candidate) <= limit:
            current = candidate
        else:
            units.append(current)
            current = sentence
    if current:
        units.append(current)
    return units


def split_into_chunks(
    text: str, max_chars: int = config.DEFAULT_CHUNK_SIZE
) -> list[str]:
    """Split ``text`` into chunks of at most ``max_chars`` characters.

    Paragraph boundaries are preferred, then sentence boundaries, then word
    boundaries. A single word longer than the limit is split by characters as
    a last resort. No text is ever discarded: concatenating all chunks (and
    ignoring whitespace) reproduces the input.

    Raises:
        TextProcessingError: If ``max_chars`` is outside the allowed range.
    """
    if not config.MIN_CHUNK_SIZE <= max_chars <= config.MAX_CHUNK_SIZE:
        raise TextProcessingError(
            f"Chunk size must be between {config.MIN_CHUNK_SIZE} and "
            f"{config.MAX_CHUNK_SIZE} characters (got {max_chars})."
        )

    units: list[str] = []
    for paragraph in text.split("\n\n"):
        paragraph = paragraph.strip()
        if paragraph:
            units.extend(_split_paragraph(paragraph, max_chars))

    chunks: list[str] = []
    current = ""
    for unit in units:
        candidate = f"{current}\n\n{unit}" if current else unit
        if len(candidate) <= max_chars:
            current = candidate
        else:
            chunks.append(current)
            current = unit
    if current:
        chunks.append(current)

    logger.info("Split text into %d chunk(s) (limit %d chars)", len(chunks), max_chars)
    return chunks


def prepare_chunks(text: str, max_chars: int = config.DEFAULT_CHUNK_SIZE) -> list[str]:
    """Normalize ``text`` and split it into chunks (convenience wrapper)."""
    return split_into_chunks(normalize_text(text), max_chars)
