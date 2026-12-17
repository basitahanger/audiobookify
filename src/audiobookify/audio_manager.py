"""Manage temporary audio segments, merge them with pydub and save the result."""

from __future__ import annotations

import logging
import os
import shutil
import sys
import tempfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from pydub import AudioSegment
from pydub.exceptions import CouldntDecodeError, CouldntEncodeError

from . import config
from .exceptions import (
    AudioMergeError,
    FFmpegNotFoundError,
    OutputPathError,
    OverwriteDeclinedError,
    OverwriteProtectedError,
)

logger = logging.getLogger(__name__)


def check_ffmpeg() -> None:
    """Verify that FFmpeg and FFprobe are available on the PATH.

    Raises:
        FFmpegNotFoundError: With installation hints if either is missing.
    """
    missing = [tool for tool in ("ffmpeg", "ffprobe") if shutil.which(tool) is None]
    if missing:
        raise FFmpegNotFoundError(
            f"{' and '.join(missing)} not found on PATH. FFmpeg is a separate "
            "program (not a pip package) required for merging audio. Install it "
            "(Windows: 'winget install ffmpeg'; macOS: 'brew install ffmpeg'; "
            "Debian/Ubuntu: 'sudo apt install ffmpeg'), then open a new terminal "
            "and check with 'ffmpeg -version'."
        )


@contextmanager
def temporary_workspace() -> Iterator[Path]:
    """Create a temporary directory for audio segments and always delete it."""
    with tempfile.TemporaryDirectory(
        prefix=config.TEMP_DIR_PREFIX, ignore_cleanup_errors=True
    ) as name:
        workspace = Path(name)
        logger.debug("Created temporary workspace %s", workspace)
        try:
            yield workspace
        finally:
            logger.debug("Removing temporary workspace %s", workspace)


def resolve_output_path(output: str | None, pdf_path: Path) -> Path:
    """Work out the absolute path of the MP3 that will be written.

    Rules:
      * No ``output``: ``<output dir>/<pdf name>.mp3``.
      * A bare file name (no folder part): placed inside the output dir.
      * A path with folders (relative to the current directory, absolute, or
        starting with ``~``): used as given.
      * A missing extension becomes ``.mp3``; any other extension is rejected.

    Raises:
        OutputPathError: If the path is empty or has an unsupported extension.
    """
    if output is None:
        target = config.get_output_dir() / f"{pdf_path.stem}{config.OUTPUT_EXTENSION}"
    else:
        if not output.strip():
            raise OutputPathError("The --output value must not be empty.")
        candidate = Path(output).expanduser()
        if candidate.parent == Path(".") and not candidate.is_absolute():
            candidate = config.get_output_dir() / candidate
        target = candidate

    if target.suffix == "":
        target = target.with_name(target.name + config.OUTPUT_EXTENSION)
    elif target.suffix.lower() != config.OUTPUT_EXTENSION:
        raise OutputPathError(
            f"Output file must end in {config.OUTPUT_EXTENSION} "
            f"(got '{target.suffix}')."
        )
    return target.resolve()


def is_interactive() -> bool:
    """Return True when a person can answer prompts on the terminal."""
    try:
        return sys.stdin.isatty()
    except (AttributeError, ValueError):
        return False


def prepare_output_path(
    path: Path,
    *,
    force: bool = False,
    prompt_fn: Callable[[str], str] | None = None,
) -> Path:
    """Validate ``path`` and protect an existing file from accidental overwrite.

    Creates missing parent folders. If the file exists: ``force`` allows
    overwriting; otherwise an interactive terminal is asked for confirmation
    and a non-interactive run fails with a clear message.

    Raises:
        OutputPathError: Path is a directory, cannot be created or is not writable.
        OverwriteProtectedError: File exists, not interactive, and no ``force``.
        OverwriteDeclinedError: The user answered "no".
    """
    if path.is_dir():
        raise OutputPathError(f"Output path is a directory, not a file: {path}")

    if path.exists() and not force:
        if not is_interactive():
            raise OverwriteProtectedError(
                f"Output file already exists: {path}\n"
                "Use --force to overwrite it, or choose another name with --output."
            )
        ask = prompt_fn or input
        try:
            answer = ask(f"'{path}' already exists. Overwrite? [y/N]: ")
        except EOFError:
            answer = ""
        if answer.strip().lower() not in {"y", "yes"}:
            raise OverwriteDeclinedError("Cancelled: existing file was not overwritten.")

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except PermissionError as exc:
        raise OutputPathError(f"Permission denied creating folder: {path.parent}") from exc
    except OSError as exc:
        raise OutputPathError(f"Cannot create output folder {path.parent}: {exc}") from exc

    if not os.access(path.parent, os.W_OK):
        raise OutputPathError(f"No permission to write in folder: {path.parent}")
    return path


def merge_segments(segments: Sequence[Path], output_path: Path) -> Path:
    """Merge MP3 ``segments`` (in the given order) into one MP3 at ``output_path``.

    The result is first written to a temporary file next to the destination and
    then moved into place, so a failure never leaves a half-written MP3 and
    never destroys an existing file.

    Raises:
        AudioMergeError: No segments, undecodable audio, or export failure.
        FFmpegNotFoundError: FFmpeg is missing.
        OutputPathError: The destination cannot be written.
    """
    if not segments:
        raise AudioMergeError("There are no audio segments to merge.")
    check_ffmpeg()

    partial: Path | None = None
    try:
        combined = AudioSegment.empty()
        for position, segment_path in enumerate(segments, start=1):
            logger.info("Merging segment %d/%d", position, len(segments))
            combined += AudioSegment.from_mp3(str(segment_path))

        with tempfile.NamedTemporaryFile(
            dir=output_path.parent, prefix=".audiobookify_", suffix=".part", delete=False
        ) as handle:
            partial = Path(handle.name)
        combined.export(str(partial), format="mp3")
        os.replace(partial, output_path)
        partial = None
    except FileNotFoundError as exc:
        # pydub raises this when it tries to launch a missing ffmpeg/ffprobe.
        raise FFmpegNotFoundError(
            "FFmpeg could not be started. Make sure ffmpeg and ffprobe are "
            "installed and on your PATH."
        ) from exc
    except PermissionError as exc:
        raise OutputPathError(f"Permission denied writing to: {output_path}") from exc
    except (CouldntDecodeError, CouldntEncodeError) as exc:
        raise AudioMergeError(f"FFmpeg could not process the audio: {exc}") from exc
    except OSError as exc:
        raise OutputPathError(f"Could not save {output_path}: {exc}") from exc
    finally:
        if partial is not None:
            partial.unlink(missing_ok=True)

    logger.info("Saved audiobook %s (%d bytes)", output_path.name, output_path.stat().st_size)
    return output_path
