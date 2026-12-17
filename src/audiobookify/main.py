"""Command-line interface and orchestration for Audiobookify."""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__, config
from .audio_manager import (
    check_ffmpeg,
    merge_segments,
    prepare_output_path,
    resolve_output_path,
    temporary_workspace,
)
from .exceptions import AudiobookifyError, OverwriteDeclinedError
from .pdf_reader import extract_text, validate_pdf_path
from .speech_converter import convert_chunks, validate_language
from .text_processor import normalize_text, split_into_chunks

logger = logging.getLogger("audiobookify")
_FILE_HANDLER_NAME = "audiobookify_file"
_CONSOLE_HANDLER_NAME = "audiobookify_console"


def _chunk_size(value: str) -> int:
    """argparse type: an integer within the allowed chunk-size range."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{value}' is not a whole number.") from None
    if not config.MIN_CHUNK_SIZE <= number <= config.MAX_CHUNK_SIZE:
        raise argparse.ArgumentTypeError(
            f"must be between {config.MIN_CHUNK_SIZE} and {config.MAX_CHUNK_SIZE}."
        )
    return number


def build_parser() -> argparse.ArgumentParser:
    """Create the argument parser."""
    parser = argparse.ArgumentParser(
        prog="audiobookify",
        description="Convert a PDF document into an MP3 audiobook using gTTS. "
        "Requires an internet connection and FFmpeg.",
        epilog="Example: python -m audiobookify input/book.pdf --output my_book.mp3 --lang en",
    )
    parser.add_argument("pdf", metavar="PDF", type=Path, help="path to the PDF file to convert")
    parser.add_argument(
        "-o", "--output", metavar="FILE",
        help="output MP3 name or path (default: output/<pdf name>.mp3; "
        "a bare name is placed in the output/ folder)",
    )
    parser.add_argument(
        "-l", "--lang", default=config.DEFAULT_LANGUAGE, metavar="CODE",
        help=f"gTTS language code, e.g. en, fr, es, de (default: {config.DEFAULT_LANGUAGE})",
    )
    parser.add_argument(
        "-c", "--chunk-size", type=_chunk_size, default=config.DEFAULT_CHUNK_SIZE, metavar="N",
        help=f"maximum characters per text chunk, {config.MIN_CHUNK_SIZE}-"
        f"{config.MAX_CHUNK_SIZE} (default: {config.DEFAULT_CHUNK_SIZE})",
    )
    parser.add_argument(
        "-f", "--force", action="store_true",
        help="overwrite an existing output file without asking "
        "(required when running without an interactive terminal)",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="also print log messages to the console")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments (``argv`` defaults to ``sys.argv[1:]``)."""
    return build_parser().parse_args(argv)


def setup_logging(verbose: bool = False, log_dir: Path | None = None) -> None:
    """Configure logging once; calling it again never adds duplicate handlers.

    Logs go to ``logs/audiobookify.log`` (rotating). Document text is never
    logged, only counts, file names and error types.
    """
    logger.setLevel(logging.DEBUG)
    # Keep propagation enabled so pytest caplog and applications embedding
    # Audiobookify can observe package log records. The named handlers below
    # still write to the configured file/console destinations.
    logger.propagate = True
    formatter = logging.Formatter(config.LOG_FORMAT)
    existing = {handler.get_name() for handler in logger.handlers}

    if _FILE_HANDLER_NAME not in existing:
        directory = log_dir or config.get_log_dir()
        try:
            directory.mkdir(parents=True, exist_ok=True)
            file_handler = logging.handlers.RotatingFileHandler(
                directory / config.LOG_FILE_NAME,
                maxBytes=config.LOG_MAX_BYTES,
                backupCount=config.LOG_BACKUP_COUNT,
                encoding="utf-8",
            )
        except OSError as exc:
            print(f"Warning: file logging disabled ({exc}).", file=sys.stderr)
        else:
            file_handler.set_name(_FILE_HANDLER_NAME)
            file_handler.setLevel(logging.DEBUG)
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)

    if verbose and _CONSOLE_HANDLER_NAME not in existing:
        console = logging.StreamHandler(sys.stderr)
        console.set_name(_CONSOLE_HANDLER_NAME)
        console.setLevel(logging.INFO)
        console.setFormatter(formatter)
        logger.addHandler(console)


def _say(message: str) -> None:
    """Print a user-facing progress message."""
    print(message, flush=True)


def run(args: argparse.Namespace) -> Path:
    """Run the full PDF-to-MP3 workflow and return the output path.

    Raises:
        AudiobookifyError: For any expected failure.
    """
    pdf_path = validate_pdf_path(args.pdf)
    lang = validate_language(args.lang)
    output_path = resolve_output_path(args.output, pdf_path)
    prepare_output_path(output_path, force=args.force)
    check_ffmpeg()
    logger.info("Starting conversion of %s (lang=%s, chunk=%d)", pdf_path.name, lang, args.chunk_size)

    _say(f"[1/4] Reading PDF: {pdf_path.name}")
    raw_text = extract_text(pdf_path)

    _say("[2/4] Cleaning text and splitting into chunks")
    chunks = split_into_chunks(normalize_text(raw_text), args.chunk_size)
    _say(f"      {len(chunks)} chunk(s) to convert")

    with temporary_workspace() as workspace:
        _say("[3/4] Converting text to speech (needs internet)")
        segments = convert_chunks(
            chunks,
            lang,
            workspace,
            progress=lambda done, total: _say(f"      Chunk {done}/{total}"),
        )
        _say("[4/4] Merging audio and saving the MP3")
        merge_segments(segments, output_path)

    _say(f"Success! Audiobook saved to: {output_path}")
    logger.info("Finished: %s", output_path.name)
    return output_path


def main(argv: Sequence[str] | None = None) -> int:
    """Program entry point. Returns the process exit code."""
    args = parse_args(argv)
    setup_logging(verbose=args.verbose)
    try:
        run(args)
    except OverwriteDeclinedError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except AudiobookifyError as exc:
        logger.error("%s: %s", type(exc).__name__, exc)
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        logger.warning("Interrupted by user")
        print("\nInterrupted. Temporary files were removed.", file=sys.stderr)
        return 130
    except Exception:  # last resort: log the traceback, show a short message
        logger.exception("Unexpected error")
        print(
            f"Unexpected error. Details were written to {config.get_log_dir() / config.LOG_FILE_NAME}",
            file=sys.stderr,
        )
        return 1
    return 0
