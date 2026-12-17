"""Tests for audiobookify.main: CLI parsing, workflow and error handling."""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

import pytest
import requests

from audiobookify import __version__, audio_manager, main as cli, speech_converter
from audiobookify.exceptions import TTSConnectionError
from tests import build_pdf


class FakeGTTS:
    def __init__(self, text: str, lang: str = "en") -> None:
        self.text, self.lang = text, lang

    def save(self, path: str) -> None:
        Path(path).write_bytes(f"[{self.lang}]{self.text}|".encode())


class FakeSegment:
    def __init__(self, data: bytes = b"") -> None:
        self.data = data

    def __add__(self, other: "FakeSegment") -> "FakeSegment":
        return FakeSegment(self.data + other.data)

    def export(self, path: str, format: str) -> None:
        Path(path).write_bytes(self.data)


class FakeAudioSegment:
    @staticmethod
    def empty() -> FakeSegment:
        return FakeSegment()

    @staticmethod
    def from_mp3(path: str) -> FakeSegment:
        return FakeSegment(Path(path).read_bytes())


@pytest.fixture(autouse=True)
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Send outputs/logs to tmp dirs and reset logging handlers around each test."""
    monkeypatch.setenv("AUDIOBOOKIFY_OUTPUT_DIR", str(tmp_path / "output"))
    monkeypatch.setenv("AUDIOBOOKIFY_LOG_DIR", str(tmp_path / "logs"))
    yield tmp_path
    for handler in list(cli.logger.handlers):
        handler.close()
        cli.logger.removeHandler(handler)


@pytest.fixture
def pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mock every network / FFmpeg dependency of the pipeline."""
    monkeypatch.setattr(speech_converter, "gTTS", FakeGTTS)
    monkeypatch.setattr(audio_manager, "AudioSegment", FakeAudioSegment)
    monkeypatch.setattr(audio_manager, "check_ffmpeg", lambda: None)
    monkeypatch.setattr(cli, "check_ffmpeg", lambda: None)
    monkeypatch.setattr(audio_manager, "is_interactive", lambda: False)


@pytest.fixture
def pdf(tmp_path: Path) -> Path:
    return build_pdf(tmp_path / "book.pdf", [["Chapter one is short."], [], ["The end."]])


# --- Argument parsing ------------------------------------------------------------------------
def test_parse_defaults() -> None:
    args = cli.parse_args(["input/book.pdf"])
    assert args.pdf == Path("input/book.pdf")
    assert args.output is None and args.lang == "en" and args.chunk_size == 4000
    assert not args.force and not args.verbose


def test_parse_all_options() -> None:
    args = cli.parse_args(["b.pdf", "--output", "my.mp3", "--lang", "fr", "--chunk-size", "1500", "-f", "-v"])
    assert (args.output, args.lang, args.chunk_size, args.force, args.verbose) == ("my.mp3", "fr", 1500, True, True)


def test_pdf_argument_is_required(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.parse_args([])
    assert exc.value.code == 2
    assert "PDF" in capsys.readouterr().err


@pytest.mark.parametrize("bad", ["abc", "50", "99999", "-1"])
def test_invalid_chunk_size_is_rejected(bad: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.parse_args(["b.pdf", "--chunk-size", bad])
    assert exc.value.code == 2
    assert "chunk-size" in capsys.readouterr().err


def test_help_text(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.parse_args(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for option in ("--output", "--lang", "--chunk-size", "--force"):
        assert option in out


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        cli.parse_args(["--version"])
    assert __version__ in capsys.readouterr().out


def test_python_dash_m_help_works() -> None:
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-m", "audiobookify", "--help"],
        cwd=root, env={"PYTHONPATH": str(root / "src"), "PATH": ""},
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0 and "Convert a PDF" in result.stdout


# --- Successful workflow -----------------------------------------------------------------------
def test_end_to_end_with_mocks(pipeline: None, pdf: Path, isolated_env: Path,
                               capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main([str(pdf)])
    assert code == 0
    output = isolated_env / "output" / "book.mp3"
    assert output.exists()
    audio = output.read_bytes().decode()
    assert audio.startswith("[en]") and "Chapter one is short." in audio
    assert audio.index("Chapter one") < audio.index("The end.")
    out = capsys.readouterr().out
    assert f"Success! Audiobook saved to: {output.resolve()}" in out
    assert "[1/4]" in out and "[4/4]" in out


def test_custom_output_language_and_small_chunks(pipeline: None, pdf: Path, isolated_env: Path) -> None:
    code = cli.main([str(pdf), "--output", "custom.mp3", "--lang", "FR", "--chunk-size", "100"])
    assert code == 0
    assert (isolated_env / "output" / "custom.mp3").read_bytes().decode().startswith("[fr]")


def test_pdf_outside_project_and_output_in_new_folder(pipeline: None, pdf: Path, isolated_env: Path) -> None:
    target = isolated_env / "deep" / "folder" / "out.mp3"
    assert cli.main([str(pdf), "-o", str(target)]) == 0
    assert target.exists()


def test_temp_workspace_removed_after_success(pipeline: None, pdf: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Path] = []
    real = cli.convert_chunks

    def spy(chunks, lang, workspace, **kwargs):
        seen.append(workspace)
        return real(chunks, lang, workspace, **kwargs)

    monkeypatch.setattr(cli, "convert_chunks", spy)
    assert cli.main([str(pdf)]) == 0
    assert seen and not seen[0].exists()


# --- Failure paths ---------------------------------------------------------------------------------
def test_missing_input_file(isolated_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([str(isolated_env / "nope.pdf")]) == 1
    assert "Input file not found" in capsys.readouterr().err


def test_non_pdf_input(isolated_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text_file = isolated_env / "a.txt"
    text_file.write_text("hi")
    assert cli.main([str(text_file)]) == 1
    assert "only .pdf" in capsys.readouterr().err


def test_unsupported_language(pipeline: None, pdf: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([str(pdf), "--lang", "klingon"]) == 1
    assert "Unsupported language" in capsys.readouterr().err


def test_bad_output_extension(pipeline: None, pdf: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([str(pdf), "--output", "x.wav"]) == 1
    assert ".mp3" in capsys.readouterr().err


def test_scanned_pdf_explains_ocr(pipeline: None, isolated_env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    scanned = build_pdf(isolated_env / "scan.pdf", [[], []])
    assert cli.main([str(scanned)]) == 1
    err = capsys.readouterr().err
    assert "OCR" in err and "scanned" in err


def test_missing_ffmpeg_fails_before_any_tts(pdf: Path, monkeypatch: pytest.MonkeyPatch,
                                             capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(audio_manager.shutil, "which", lambda name: None)
    called: list[int] = []
    monkeypatch.setattr(cli, "convert_chunks", lambda *a, **k: called.append(1))
    assert cli.main([str(pdf)]) == 1
    assert "FFmpeg" in capsys.readouterr().err and not called


def test_network_failure_cleans_temp_and_reports(pipeline: None, pdf: Path, isolated_env: Path,
                                                 monkeypatch: pytest.MonkeyPatch,
                                                 capsys: pytest.CaptureFixture[str]) -> None:
    workspaces: list[Path] = []

    def offline(chunks, lang, workspace, **kwargs):
        workspaces.append(workspace)
        (workspace / "segment_00001.mp3").write_bytes(b"partial")
        raise TTSConnectionError("Could not reach the Google text-to-speech service.")

    monkeypatch.setattr(cli, "convert_chunks", offline)
    assert cli.main([str(pdf)]) == 1
    assert "Could not reach" in capsys.readouterr().err
    assert workspaces and not workspaces[0].exists()
    assert not (isolated_env / "output" / "book.mp3").exists()


def test_real_converter_retries_then_fails_gracefully(pipeline: None, pdf: Path,
                                                      monkeypatch: pytest.MonkeyPatch,
                                                      capsys: pytest.CaptureFixture[str]) -> None:
    class Offline(FakeGTTS):
        def save(self, path: str) -> None:
            raise requests.exceptions.ConnectionError("offline")

    monkeypatch.setattr(speech_converter, "gTTS", Offline)
    monkeypatch.setattr(speech_converter.time, "sleep", lambda s: None)
    assert cli.main([str(pdf)]) == 1
    assert "internet" in capsys.readouterr().err


def test_unexpected_error_is_logged_not_leaked(pipeline: None, pdf: Path, isolated_env: Path,
                                               monkeypatch: pytest.MonkeyPatch,
                                               capsys: pytest.CaptureFixture[str]) -> None:
    def explode(*a, **k):
        raise ZeroDivisionError("secret internals")

    monkeypatch.setattr(cli, "extract_text", explode)
    assert cli.main([str(pdf)]) == 1
    err = capsys.readouterr().err
    assert "Unexpected error" in err and "secret internals" not in err
    assert "ZeroDivisionError" in (isolated_env / "logs" / "audiobookify.log").read_text()


def test_keyboard_interrupt_returns_130(pipeline: None, pdf: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupt(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "extract_text", interrupt)
    assert cli.main([str(pdf)]) == 130


# --- Overwrite behaviour -------------------------------------------------------------------------------
def test_existing_output_non_interactive_is_protected(pipeline: None, pdf: Path, isolated_env: Path,
                                                      capsys: pytest.CaptureFixture[str]) -> None:
    existing = isolated_env / "output" / "book.mp3"
    existing.parent.mkdir()
    existing.write_bytes(b"old")
    assert cli.main([str(pdf)]) == 1
    assert "--force" in capsys.readouterr().err
    assert existing.read_bytes() == b"old"


def test_force_overwrites(pipeline: None, pdf: Path, isolated_env: Path) -> None:
    existing = isolated_env / "output" / "book.mp3"
    existing.parent.mkdir()
    existing.write_bytes(b"old")
    assert cli.main([str(pdf), "--force"]) == 0
    assert existing.read_bytes() != b"old"


def test_interactive_confirmation_yes_and_no(pipeline: None, pdf: Path, isolated_env: Path,
                                             monkeypatch: pytest.MonkeyPatch,
                                             capsys: pytest.CaptureFixture[str]) -> None:
    existing = isolated_env / "output" / "book.mp3"
    existing.parent.mkdir()
    existing.write_bytes(b"old")
    monkeypatch.setattr(audio_manager, "is_interactive", lambda: True)

    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    assert cli.main([str(pdf)]) == 1
    assert "not overwritten" in capsys.readouterr().err
    assert existing.read_bytes() == b"old"

    monkeypatch.setattr("builtins.input", lambda prompt="": "y")
    assert cli.main([str(pdf)]) == 0
    assert existing.read_bytes() != b"old"


# --- Logging ---------------------------------------------------------------------------------------------------
def test_setup_logging_is_idempotent(isolated_env: Path) -> None:
    def ours() -> list[str]:
        # pytest may attach its own capture handlers; count only ours.
        return [h.get_name() for h in cli.logger.handlers if (h.get_name() or "").startswith("audiobookify_")]

    assert ours() == []
    cli.setup_logging()
    cli.setup_logging(verbose=True)
    cli.setup_logging(verbose=True)
    cli.setup_logging()
    assert sorted(ours()) == ["audiobookify_console", "audiobookify_file"]


def test_log_file_never_contains_document_text(pipeline: None, isolated_env: Path) -> None:
    secret = build_pdf(isolated_env / "s.pdf", [["Top secret passphrase."]])
    assert cli.main([str(secret)]) == 0
    log_text = (isolated_env / "logs" / "audiobookify.log").read_text()
    assert "passphrase" not in log_text
    assert "Finished" in log_text


def test_unwritable_log_dir_does_not_crash(isolated_env: Path, monkeypatch: pytest.MonkeyPatch,
                                           capsys: pytest.CaptureFixture[str]) -> None:
    def deny(self, *a, **k):
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "mkdir", deny)
    cli.setup_logging()
    assert "file logging disabled" in capsys.readouterr().err
    assert logging.getLogger("audiobookify") is cli.logger
