"""Convert text chunks to MP3 audio segments using gTTS (Google Translate TTS)."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import requests
from gtts import gTTS
from gtts.lang import tts_langs
from gtts.tts import gTTSError

from . import config
from .exceptions import (
    SpeechConversionError,
    TTSConnectionError,
    TTSServiceError,
    UnsupportedLanguageError,
)
from .text_processor import is_speakable

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int], None]


def validate_language(lang: str) -> str:
    """Return the canonical gTTS language code for ``lang`` (case-insensitive).

    The list of supported languages ships with gTTS, so no network is needed.

    Raises:
        UnsupportedLanguageError: If the code is not supported.
    """
    supported = tts_langs()
    lookup = {code.lower(): code for code in supported}
    canonical = lookup.get(lang.strip().lower())
    if canonical is None:
        examples = ", ".join(sorted(supported)[:10])
        raise UnsupportedLanguageError(
            f"Unsupported language code '{lang}'. Examples of valid codes: "
            f"{examples}, ... (see the gTTS documentation for the full list)."
        )
    return canonical


def _is_connection_failure(exc: Exception) -> bool:
    """Decide whether ``exc`` means the service could not be reached at all."""
    if isinstance(exc, (requests.exceptions.ConnectionError, requests.exceptions.Timeout)):
        return True
    if isinstance(exc, gTTSError):
        return exc.rsp is None  # gTTS sets no response when it never connected
    return isinstance(exc, (ConnectionError, TimeoutError))


def convert_chunk(
    text: str,
    lang: str,
    destination: Path,
    *,
    max_retries: int = config.TTS_MAX_RETRIES,
    retry_delay: float = config.TTS_RETRY_DELAY_SECONDS,
) -> Path:
    """Convert one chunk of text to an MP3 file at ``destination``.

    Transient failures are retried up to ``max_retries`` times with a growing
    delay between attempts.

    Raises:
        TTSConnectionError: The service could not be reached.
        TTSServiceError: The service answered with an error.
        SpeechConversionError: Any other conversion failure (including a local
            file-system problem while saving).
    """
    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            gTTS(text=text, lang=lang).save(str(destination))
            return destination
        except (gTTSError, requests.exceptions.RequestException, ConnectionError, TimeoutError) as exc:
            last_error = exc
            logger.warning(
                "TTS attempt %d/%d failed: %s", attempt, max_retries, type(exc).__name__
            )
            if attempt < max_retries:
                time.sleep(retry_delay * attempt)
        except AssertionError as exc:  # gTTS: "No text to speak"
            raise SpeechConversionError(
                "gTTS found nothing to speak in this text chunk."
            ) from exc
        except OSError as exc:
            raise SpeechConversionError(
                f"Could not write the audio segment '{destination.name}': {exc}"
            ) from exc

    assert last_error is not None
    if _is_connection_failure(last_error):
        raise TTSConnectionError(
            "Could not reach the Google text-to-speech service. gTTS needs an "
            "internet connection; check your network, proxy or firewall and try again."
        ) from last_error
    raise TTSServiceError(
        f"The text-to-speech service returned an error after {max_retries} attempts "
        f"({last_error}). This can be a temporary outage or rate limiting; wait a "
        "few minutes and try again."
    ) from last_error


def convert_chunks(
    chunks: Sequence[str],
    lang: str,
    workspace: Path,
    *,
    progress: ProgressCallback | None = None,
    max_retries: int = config.TTS_MAX_RETRIES,
    retry_delay: float = config.TTS_RETRY_DELAY_SECONDS,
) -> list[Path]:
    """Convert every chunk to an MP3 segment inside ``workspace``.

    Segments are named in order (``segment_00001.mp3`` ...) so the returned
    list can be merged directly. Chunks that contain no letters or digits
    (for example a lone "* * *") cannot be spoken and are skipped with a
    logged warning; all real text is converted.

    Raises:
        SpeechConversionError: If there was nothing speakable at all, or a
            chunk failed (see :func:`convert_chunk`).
    """
    segments: list[Path] = []
    total = len(chunks)
    for index, chunk in enumerate(chunks, start=1):
        if progress:
            progress(index, total)
        if not is_speakable(chunk):
            logger.warning("Skipping chunk %d/%d: no speakable characters.", index, total)
            continue
        destination = workspace / config.SEGMENT_NAME_TEMPLATE.format(index=index)
        convert_chunk(
            chunk,
            lang,
            destination,
            max_retries=max_retries,
            retry_delay=retry_delay,
        )
        logger.info("Converted chunk %d/%d (%d characters)", index, total, len(chunk))
        segments.append(destination)

    if not segments:
        raise SpeechConversionError("The document has no speakable text to convert.")
    return segments
