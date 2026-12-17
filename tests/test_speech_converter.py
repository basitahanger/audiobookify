"""Tests for audiobookify.speech_converter (gTTS is always mocked)."""

from __future__ import annotations

from pathlib import Path

import pytest
import requests
from gtts.tts import gTTSError

from audiobookify import speech_converter
from audiobookify.exceptions import (
    SpeechConversionError,
    TTSConnectionError,
    TTSServiceError,
    UnsupportedLanguageError,
)


class FakeResponse:
    status_code = 429
    reason = "Too Many Requests"


class FakeGTTS:
    """Stand-in for gtts.gTTS that records calls and writes fake audio."""

    calls: list[tuple[str, str]] = []

    def __init__(self, text: str, lang: str = "en") -> None:
        self.text, self.lang = text, lang
        FakeGTTS.calls.append((text, lang))

    def save(self, path: str) -> None:
        Path(path).write_bytes(f"AUDIO:{self.text}".encode())


@pytest.fixture(autouse=True)
def _reset_fake() -> None:
    FakeGTTS.calls = []


@pytest.fixture
def fake_gtts(monkeypatch: pytest.MonkeyPatch) -> type[FakeGTTS]:
    monkeypatch.setattr(speech_converter, "gTTS", FakeGTTS)
    return FakeGTTS


def failing_gtts(error: Exception, fail_times: int | None = None) -> type:
    """Build a fake gTTS that raises ``error`` (always, or ``fail_times`` times)."""

    class Failing(FakeGTTS):
        attempts = 0

        def save(self, path: str) -> None:
            Failing.attempts += 1
            if fail_times is None or Failing.attempts <= fail_times:
                raise error
            super().save(path)

    return Failing


class TestValidateLanguage:
    def test_accepts_and_canonicalises(self) -> None:
        assert speech_converter.validate_language("EN") == "en"
        assert speech_converter.validate_language(" zh-cn ") == "zh-CN"

    def test_rejects_unknown(self) -> None:
        with pytest.raises(UnsupportedLanguageError, match="xx-bogus"):
            speech_converter.validate_language("xx-bogus")


class TestConvertChunk:
    def test_writes_file(self, fake_gtts: type, tmp_path: Path) -> None:
        dest = tmp_path / "a.mp3"
        result = speech_converter.convert_chunk("Hello", "en", dest)
        assert result == dest and dest.read_bytes() == b"AUDIO:Hello"
        assert fake_gtts.calls == [("Hello", "en")]

    def test_retries_then_succeeds(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        flaky = failing_gtts(requests.exceptions.ConnectionError("down"), fail_times=2)
        monkeypatch.setattr(speech_converter, "gTTS", flaky)
        dest = tmp_path / "a.mp3"
        speech_converter.convert_chunk("Hi", "en", dest, max_retries=3, retry_delay=0)
        assert flaky.attempts == 3 and dest.exists()

    def test_network_failure_raises_connection_error(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        dead = failing_gtts(requests.exceptions.ConnectionError("no route"))
        monkeypatch.setattr(speech_converter, "gTTS", dead)
        with pytest.raises(TTSConnectionError, match="internet"):
            speech_converter.convert_chunk("Hi", "en", tmp_path / "a.mp3", max_retries=2, retry_delay=0)
        assert dead.attempts == 2

    def test_gtts_error_without_response_is_connection_failure(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(speech_converter, "gTTS", failing_gtts(gTTSError("Failed to connect")))
        with pytest.raises(TTSConnectionError):
            speech_converter.convert_chunk("Hi", "en", tmp_path / "a.mp3", max_retries=1, retry_delay=0)

    def test_service_error_with_response(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        error = gTTSError("429 from TTS API", response=FakeResponse())
        monkeypatch.setattr(speech_converter, "gTTS", failing_gtts(error))
        with pytest.raises(TTSServiceError, match="rate limiting"):
            speech_converter.convert_chunk("Hi", "en", tmp_path / "a.mp3", max_retries=1, retry_delay=0)

    def test_nothing_to_speak_assertion(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(speech_converter, "gTTS", failing_gtts(AssertionError("No text to speak")))
        with pytest.raises(SpeechConversionError, match="nothing to speak"):
            speech_converter.convert_chunk("...", "en", tmp_path / "a.mp3", retry_delay=0)

    def test_disk_error_is_wrapped(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setattr(speech_converter, "gTTS", failing_gtts(PermissionError("read-only")))
        with pytest.raises(SpeechConversionError, match="Could not write"):
            speech_converter.convert_chunk("Hi", "en", tmp_path / "a.mp3", retry_delay=0)

    def test_sleep_backoff_is_used(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        sleeps: list[float] = []
        monkeypatch.setattr(speech_converter.time, "sleep", sleeps.append)
        monkeypatch.setattr(
            speech_converter, "gTTS", failing_gtts(requests.exceptions.Timeout("slow"))
        )
        with pytest.raises(TTSConnectionError):
            speech_converter.convert_chunk("Hi", "en", tmp_path / "a.mp3", max_retries=3, retry_delay=1.5)
        assert sleeps == [1.5, 3.0]


class TestConvertChunks:
    def test_segments_are_ordered_and_progress_reported(self, fake_gtts: type, tmp_path: Path) -> None:
        seen: list[tuple[int, int]] = []
        segments = speech_converter.convert_chunks(
            ["one", "two", "three"], "fr", tmp_path, progress=lambda d, t: seen.append((d, t))
        )
        assert [p.name for p in segments] == [
            "segment_00001.mp3", "segment_00002.mp3", "segment_00003.mp3",
        ]
        assert [p.read_bytes() for p in segments] == [b"AUDIO:one", b"AUDIO:two", b"AUDIO:three"]
        assert seen == [(1, 3), (2, 3), (3, 3)]
        assert all(lang == "fr" for _, lang in fake_gtts.calls)

    def test_unspeakable_chunk_is_skipped_with_warning(
        self, fake_gtts: type, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level("WARNING"):
            segments = speech_converter.convert_chunks(["Hello", "* * *", "World"], "en", tmp_path)
        assert [p.read_bytes() for p in segments] == [b"AUDIO:Hello", b"AUDIO:World"]
        assert "Skipping chunk 2/3" in caplog.text

    def test_all_unspeakable_raises(self, fake_gtts: type, tmp_path: Path) -> None:
        with pytest.raises(SpeechConversionError, match="no speakable text"):
            speech_converter.convert_chunks(["***", "..."], "en", tmp_path)

    def test_failure_propagates_midway(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        dead = failing_gtts(requests.exceptions.ConnectionError("down"))
        monkeypatch.setattr(speech_converter, "gTTS", dead)
        with pytest.raises(TTSConnectionError):
            speech_converter.convert_chunks(
                ["a", "b"], "en", tmp_path, max_retries=1, retry_delay=0
            )
