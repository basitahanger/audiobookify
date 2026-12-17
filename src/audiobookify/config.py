"""Configuration defaults for Audiobookify.

Defaults live here as plain constants. A few locations can be overridden with
environment variables (see ``.env.example``); no API keys are ever required.
"""

from __future__ import annotations

import os
from pathlib import Path

# --- Defaults ---------------------------------------------------------------
DEFAULT_LANGUAGE: str = "en"
DEFAULT_CHUNK_SIZE: int = 4000
MIN_CHUNK_SIZE: int = 100
MAX_CHUNK_SIZE: int = 5000

# --- Network resilience -----------------------------------------------------
TTS_MAX_RETRIES: int = 3
TTS_RETRY_DELAY_SECONDS: float = 2.0

# --- File naming ---------------------------------------------------------------
OUTPUT_EXTENSION: str = ".mp3"
PDF_EXTENSION: str = ".pdf"
PDF_MAGIC: bytes = b"%PDF-"
TEMP_DIR_PREFIX: str = "audiobookify_"
SEGMENT_NAME_TEMPLATE: str = "segment_{index:05d}.mp3"

# --- Logging ------------------------------------------------------------------
LOG_FILE_NAME: str = "audiobookify.log"
LOG_MAX_BYTES: int = 1_000_000
LOG_BACKUP_COUNT: int = 3
LOG_FORMAT: str = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"

# --- Environment variable names ---------------------------------------------
ENV_OUTPUT_DIR: str = "AUDIOBOOKIFY_OUTPUT_DIR"
ENV_LOG_DIR: str = "AUDIOBOOKIFY_LOG_DIR"


def _detect_base_dir() -> Path:
    """Return the project root.

    When the package lives in ``<project>/src/audiobookify`` the project root
    is two levels above the package, so ``output/`` and ``logs/`` always sit
    next to ``src/`` no matter where the command is launched from. Otherwise
    (for example when installed into site-packages) the current working
    directory is used.
    """
    package_dir = Path(__file__).resolve().parent
    if package_dir.parent.name == "src":
        return package_dir.parent.parent
    return Path.cwd()


BASE_DIR: Path = _detect_base_dir()


def get_output_dir() -> Path:
    """Directory used for generated audiobooks unless an explicit path is given."""
    override = os.environ.get(ENV_OUTPUT_DIR)
    return Path(override).expanduser() if override else BASE_DIR / "output"


def get_log_dir() -> Path:
    """Directory that receives runtime log files."""
    override = os.environ.get(ENV_LOG_DIR)
    return Path(override).expanduser() if override else BASE_DIR / "logs"
