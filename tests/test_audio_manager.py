"""Tests for audiobookify.audio_manager (pydub/FFmpeg mocked unless marked)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from pydub.exceptions import CouldntDecodeError

from audiobookify import audio_manager
from audiobookify.exceptions import (
    AudioMergeError,
    FFmpegNotFoundError,
    OutputPathError,
    OverwriteDeclinedError,
    OverwriteProtectedError,
)


class FakeSegment:
    """Minimal AudioSegment look-alike: 'audio' is just bytes."""

    def __init__(self, data: bytes = b"") -> None:
        self.data = data

    def __add__(self, other: "FakeSegment") -> "FakeSegment":
        return FakeSegment(self.data + other.data)

    def export(self, path: str, format: str) -> None:
        assert format == "mp3"
        Path(path).write_bytes(self.data)


class FakeAudioSegment:
    @staticmethod
    def empty() -> FakeSegment:
        return FakeSegment()

    @staticmethod
    def from_mp3(path: str) -> FakeSegment:
        return FakeSegment(Path(path).read_bytes())


@pytest.fixture
def fake_audio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(audio_manager, "AudioSegment", FakeAudioSegment)
    monkeypatch.setattr(audio_manager, "check_ffmpeg", lambda: None)


@pytest.fixture
def segments(tmp_path: Path) -> list[Path]:
    paths = []
    for name, data in [("s1.mp3", b"AAA"), ("s2.mp3", b"BBB"), ("s3.mp3", b"CCC")]:
        path = tmp_path / name
        path.write_bytes(data)
        paths.append(path)
    return paths


# --- FFmpeg detection ---------------------------------------------------------
def test_check_ffmpeg_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(audio_manager.shutil, "which", lambda name: None)
    with pytest.raises(FFmpegNotFoundError, match="ffmpeg and ffprobe"):
        audio_manager.check_ffmpeg()


def test_check_ffmpeg_partially_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        audio_manager.shutil, "which", lambda name: "/bin/ffmpeg" if name == "ffmpeg" else None
    )
    with pytest.raises(FFmpegNotFoundError, match="ffprobe not found"):
        audio_manager.check_ffmpeg()


def test_check_ffmpeg_present(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(audio_manager.shutil, "which", lambda name: f"/usr/bin/{name}")
    audio_manager.check_ffmpeg()  # must not raise


# --- Temporary workspace ----------------------------------------------------------
def test_workspace_removed_after_success() -> None:
    with audio_manager.temporary_workspace() as workspace:
        (workspace / "x.mp3").write_bytes(b"1")
        assert workspace.is_dir()
    assert not workspace.exists()


def test_workspace_removed_after_failure() -> None:
    with pytest.raises(RuntimeError):
        with audio_manager.temporary_workspace() as workspace:
            (workspace / "x.mp3").write_bytes(b"1")
            raise RuntimeError("boom")
    assert not workspace.exists()


# --- Output path resolution ----------------------------------------------------------
@pytest.fixture
def out_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "out"
    monkeypatch.setenv("AUDIOBOOKIFY_OUTPUT_DIR", str(folder))
    return folder


def test_default_output_uses_pdf_stem(out_dir: Path) -> None:
    result = audio_manager.resolve_output_path(None, Path("/somewhere/My Book.pdf"))
    assert result == (out_dir / "My Book.mp3").resolve()


def test_bare_name_goes_to_output_dir(out_dir: Path) -> None:
    result = audio_manager.resolve_output_path("my_book.mp3", Path("x.pdf"))
    assert result == (out_dir / "my_book.mp3").resolve()


def test_missing_extension_gets_mp3(out_dir: Path) -> None:
    result = audio_manager.resolve_output_path("my_book", Path("x.pdf"))
    assert result.name == "my_book.mp3"


def test_relative_path_with_folder_is_relative_to_cwd(
    out_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = audio_manager.resolve_output_path("sub/book.mp3", Path("x.pdf"))
    assert result == (tmp_path / "sub" / "book.mp3").resolve()


def test_absolute_path_is_kept(out_dir: Path, tmp_path: Path) -> None:
    target = tmp_path / "elsewhere" / "book.MP3"
    assert audio_manager.resolve_output_path(str(target), Path("x.pdf")) == target.resolve()


@pytest.mark.parametrize("bad", ["book.wav", "book.txt", "a.b"])
def test_wrong_extension_rejected(out_dir: Path, bad: str) -> None:
    with pytest.raises(OutputPathError, match=r"\.mp3"):
        audio_manager.resolve_output_path(bad, Path("x.pdf"))


def test_blank_output_rejected(out_dir: Path) -> None:
    with pytest.raises(OutputPathError, match="empty"):
        audio_manager.resolve_output_path("   ", Path("x.pdf"))


# --- Overwrite protection and validation ------------------------------------------------
def test_new_file_creates_parent_folders(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b" / "book.mp3"
    assert audio_manager.prepare_output_path(target) == target
    assert target.parent.is_dir()


def test_directory_as_output_rejected(tmp_path: Path) -> None:
    with pytest.raises(OutputPathError, match="directory"):
        audio_manager.prepare_output_path(tmp_path)


def test_parent_that_is_a_file_rejected(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    with pytest.raises(OutputPathError, match="Cannot create"):
        audio_manager.prepare_output_path(blocker / "book.mp3")


def test_unwritable_folder_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(audio_manager.os, "access", lambda *a, **k: False)
    with pytest.raises(OutputPathError, match="No permission"):
        audio_manager.prepare_output_path(tmp_path / "book.mp3")


def test_existing_file_non_interactive_is_protected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "book.mp3"
    target.write_bytes(b"old")
    monkeypatch.setattr(audio_manager, "is_interactive", lambda: False)
    with pytest.raises(OverwriteProtectedError, match="--force"):
        audio_manager.prepare_output_path(target)
    assert target.read_bytes() == b"old"


def test_force_allows_overwrite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "book.mp3"
    target.write_bytes(b"old")
    monkeypatch.setattr(audio_manager, "is_interactive", lambda: False)
    assert audio_manager.prepare_output_path(target, force=True) == target


@pytest.mark.parametrize("answer", ["y", "YES", " yes "])
def test_interactive_yes_allows_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: str
) -> None:
    target = tmp_path / "book.mp3"
    target.write_bytes(b"old")
    monkeypatch.setattr(audio_manager, "is_interactive", lambda: True)
    assert audio_manager.prepare_output_path(target, prompt_fn=lambda _: answer) == target


@pytest.mark.parametrize("answer", ["", "n", "no", "maybe"])
def test_interactive_no_declines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: str
) -> None:
    target = tmp_path / "book.mp3"
    target.write_bytes(b"old")
    monkeypatch.setattr(audio_manager, "is_interactive", lambda: True)
    with pytest.raises(OverwriteDeclinedError):
        audio_manager.prepare_output_path(target, prompt_fn=lambda _: answer)


def test_interactive_eof_declines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "book.mp3"
    target.write_bytes(b"old")
    monkeypatch.setattr(audio_manager, "is_interactive", lambda: True)

    def raise_eof(_: str) -> str:
        raise EOFError

    with pytest.raises(OverwriteDeclinedError):
        audio_manager.prepare_output_path(target, prompt_fn=raise_eof)


# --- Merging ---------------------------------------------------------------------------------
def test_merge_keeps_segment_order(fake_audio: None, segments: list[Path], tmp_path: Path) -> None:
    output = tmp_path / "result" / "book.mp3"
    output.parent.mkdir()
    assert audio_manager.merge_segments(segments, output) == output
    assert output.read_bytes() == b"AAABBBCCC"
    assert [p.name for p in output.parent.iterdir()] == ["book.mp3"]  # no .part leftovers


def test_merge_replaces_existing_file(fake_audio: None, segments: list[Path], tmp_path: Path) -> None:
    output = tmp_path / "book.mp3"
    output.write_bytes(b"old")
    audio_manager.merge_segments(segments, output)
    assert output.read_bytes() == b"AAABBBCCC"


def test_merge_without_segments(fake_audio: None, tmp_path: Path) -> None:
    with pytest.raises(AudioMergeError, match="no audio segments"):
        audio_manager.merge_segments([], tmp_path / "book.mp3")


def test_decode_failure_keeps_old_file_and_cleans_partial(
    monkeypatch: pytest.MonkeyPatch, segments: list[Path], tmp_path: Path
) -> None:
    class Broken(FakeAudioSegment):
        @staticmethod
        def from_mp3(path: str) -> FakeSegment:
            raise CouldntDecodeError("corrupt mp3")

    monkeypatch.setattr(audio_manager, "AudioSegment", Broken)
    monkeypatch.setattr(audio_manager, "check_ffmpeg", lambda: None)
    output = tmp_path / "book.mp3"
    output.write_bytes(b"precious")
    with pytest.raises(AudioMergeError, match="corrupt mp3"):
        audio_manager.merge_segments(segments, output)
    assert output.read_bytes() == b"precious"
    assert not list(tmp_path.glob(".audiobookify_*"))


def test_export_failure_removes_partial_file(
    monkeypatch: pytest.MonkeyPatch, segments: list[Path], tmp_path: Path
) -> None:
    class DiskFull(FakeSegment):
        def export(self, path: str, format: str) -> None:
            Path(path).write_bytes(b"half")
            raise OSError("No space left on device")

    class Seg(FakeAudioSegment):
        @staticmethod
        def empty() -> FakeSegment:
            return DiskFull()

    monkeypatch.setattr(audio_manager, "AudioSegment", Seg)
    monkeypatch.setattr(audio_manager, "check_ffmpeg", lambda: None)
    # DiskFull + FakeSegment -> FakeSegment, so patch __add__ result via subclass
    DiskFull.__add__ = lambda self, other: DiskFull(self.data + other.data)  # type: ignore[assignment]
    with pytest.raises(OutputPathError, match="No space"):
        audio_manager.merge_segments(segments, tmp_path / "book.mp3")
    assert list(tmp_path.glob(".audiobookify_*")) == []
    assert not (tmp_path / "book.mp3").exists()


def test_missing_ffmpeg_executable_during_merge(
    monkeypatch: pytest.MonkeyPatch, segments: list[Path], tmp_path: Path
) -> None:
    class NoFFmpeg(FakeAudioSegment):
        @staticmethod
        def from_mp3(path: str) -> FakeSegment:
            raise FileNotFoundError("ffprobe")

    monkeypatch.setattr(audio_manager, "AudioSegment", NoFFmpeg)
    monkeypatch.setattr(audio_manager, "check_ffmpeg", lambda: None)
    with pytest.raises(FFmpegNotFoundError):
        audio_manager.merge_segments(segments, tmp_path / "book.mp3")


def test_merge_checks_ffmpeg_first(monkeypatch: pytest.MonkeyPatch, segments: list[Path], tmp_path: Path) -> None:
    monkeypatch.setattr(audio_manager.shutil, "which", lambda name: None)
    with pytest.raises(FFmpegNotFoundError):
        audio_manager.merge_segments(segments, tmp_path / "book.mp3")


@pytest.mark.ffmpeg
@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="real FFmpeg is not installed",
)
def test_real_ffmpeg_merge(tmp_path: Path) -> None:
    """Integration check: merge two real MP3 files and compare durations."""
    from pydub import AudioSegment

    paths = []
    for index, millis in enumerate([500, 700], start=1):
        path = tmp_path / f"seg{index}.mp3"
        AudioSegment.silent(duration=millis).export(str(path), format="mp3")
        paths.append(path)

    output = tmp_path / "merged.mp3"
    audio_manager.merge_segments(paths, output)
    merged = AudioSegment.from_mp3(str(output))
    assert 1100 <= len(merged) <= 1500  # ~1200 ms plus MP3 frame padding
