"""Tests for audiobookify.text_processor."""

from __future__ import annotations

import re

import pytest

from audiobookify import config
from audiobookify.exceptions import TextProcessingError
from audiobookify.text_processor import (
    is_speakable,
    normalize_text,
    prepare_chunks,
    split_into_chunks,
)


def _squash(text: str) -> str:
    """Remove all whitespace so chunking can be compared to the source."""
    return re.sub(r"\s+", "", text)


class TestNormalize:
    def test_joins_wrapped_lines_and_collapses_spaces(self) -> None:
        assert normalize_text("Hello   world\nthis is\twrapped.") == "Hello world this is wrapped."

    def test_keeps_paragraph_breaks(self) -> None:
        result = normalize_text("One.\n\n\n\nTwo.\n   \nThree.")
        assert result == "One.\n\nTwo.\n\nThree."

    def test_rejoins_hyphenated_words(self) -> None:
        assert normalize_text("an exam-\nple of text") == "an example of text"

    def test_keeps_real_hyphens_and_punctuation(self) -> None:
        text = 'Well-known "quotes", commas; colons: dashes \u2014 and ellipses\u2026 (all!) stay?'
        assert normalize_text(text) == text

    def test_removes_soft_hyphen_and_control_chars(self) -> None:
        assert normalize_text("co\u00adop\x00erate\x07") == "cooperate"

    def test_expands_ligatures(self) -> None:
        assert normalize_text("o\ufb03ce \ufb01le") == "office file"

    def test_windows_newlines(self) -> None:
        assert normalize_text("A\r\nB\r\n\r\nC") == "A B\n\nC"

    def test_empty_and_whitespace_only(self) -> None:
        assert normalize_text("") == ""
        assert normalize_text(" \n\t \n") == ""


class TestChunking:
    def test_short_text_is_single_chunk(self) -> None:
        assert split_into_chunks("Short text.", 200) == ["Short text."]

    def test_empty_text_gives_no_chunks(self) -> None:
        assert split_into_chunks("", 200) == []

    def test_chunks_respect_limit_and_preserve_text(self) -> None:
        text = "\n\n".join(f"Sentence number {i} is here. Another one follows it!" for i in range(300))
        chunks = split_into_chunks(text, 500)
        assert len(chunks) > 1
        assert all(len(chunk) <= 500 for chunk in chunks)
        assert _squash("".join(chunks)) == _squash(text)

    def test_prefers_paragraph_boundaries(self) -> None:
        para = "x" * 60 + "."
        text = f"{para}\n\n{para}\n\n{para}"
        chunks = split_into_chunks(text, 130)
        assert chunks == [f"{para}\n\n{para}", para]

    def test_prefers_sentence_boundaries(self) -> None:
        sentence = "This sentence is exactly fifty characters long...."
        text = " ".join([sentence] * 6)
        chunks = split_into_chunks(text, 120)
        assert all(chunk.endswith("....") for chunk in chunks)
        assert _squash("".join(chunks)) == _squash(text)

    def test_decimal_numbers_are_not_split(self) -> None:
        text = "Pi is 3.14159 roughly. " * 20
        chunks = split_into_chunks(text.strip(), 100)
        assert all("3.14159" in chunk for chunk in chunks)

    def test_long_sentence_splits_on_words(self) -> None:
        text = " ".join(f"word{i}" for i in range(200))
        chunks = split_into_chunks(text, 100)
        assert all(len(chunk) <= 100 for chunk in chunks)
        assert " ".join(chunks).split() == text.split()

    def test_giant_token_is_hard_split_without_loss(self) -> None:
        text = "a" * 450
        chunks = split_into_chunks(text, 100)
        assert [len(c) for c in chunks] == [100, 100, 100, 100, 50]
        assert "".join(chunks) == text

    def test_order_is_preserved(self) -> None:
        text = " ".join(f"Item{i}." for i in range(500))
        chunks = split_into_chunks(text, 150)
        numbers = [int(n) for n in re.findall(r"Item(\d+)", " ".join(chunks))]
        assert numbers == list(range(500))

    @pytest.mark.parametrize("bad", [0, 99, 5001, -5])
    def test_invalid_limit_raises(self, bad: int) -> None:
        with pytest.raises(TextProcessingError, match="between"):
            split_into_chunks("text", bad)

    def test_prepare_chunks_normalizes_first(self) -> None:
        chunks = prepare_chunks("Hello\nthere.\n\n\nBye.", config.MIN_CHUNK_SIZE)
        assert chunks == ["Hello there.\n\nBye."]


def test_is_speakable() -> None:
    assert is_speakable("Hello")
    assert is_speakable("42")
    assert not is_speakable("* * * \u2014 ...")
    assert not is_speakable("")
