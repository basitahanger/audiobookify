"""Custom exceptions for Audiobookify.

Every error that the application raises on purpose derives from
:class:`AudiobookifyError`, so the command-line entry point can catch that one
class and show a clean, actionable message instead of a traceback.
"""


class AudiobookifyError(Exception):
    """Base class for all expected Audiobookify errors."""


# --- Input / PDF problems ---------------------------------------------------
class InvalidInputError(AudiobookifyError):
    """The input path is missing, not a file, unreadable, or not a PDF."""


class PDFReadError(AudiobookifyError):
    """The PDF is corrupted or could not be parsed."""


class EncryptedPDFError(PDFReadError):
    """The PDF is password protected and cannot be opened without a password."""


class EmptyDocumentError(AudiobookifyError):
    """The PDF contains no extractable text (for example a scanned document)."""


# --- Text processing ---------------------------------------------------------
class TextProcessingError(AudiobookifyError):
    """Text could not be processed (for example an invalid chunk size)."""


# --- Text-to-speech ----------------------------------------------------------
class UnsupportedLanguageError(AudiobookifyError):
    """The requested language code is not supported by gTTS."""


class SpeechConversionError(AudiobookifyError):
    """Text-to-speech conversion failed."""


class TTSConnectionError(SpeechConversionError):
    """The Google TTS service could not be reached (network problem)."""


class TTSServiceError(SpeechConversionError):
    """The Google TTS service responded with an error (rate limit, outage...)."""


# --- Audio and output --------------------------------------------------------
class FFmpegNotFoundError(AudiobookifyError):
    """FFmpeg / FFprobe could not be found on the system PATH."""


class AudioMergeError(AudiobookifyError):
    """Audio segments could not be merged or exported."""


class OutputPathError(AudiobookifyError):
    """The output path is invalid or not writable."""


class OverwriteProtectedError(OutputPathError):
    """The output file exists and overwriting was not allowed."""


class OverwriteDeclinedError(OutputPathError):
    """The user declined to overwrite an existing output file."""
