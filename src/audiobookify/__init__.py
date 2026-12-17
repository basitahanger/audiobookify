"""Audiobookify: convert PDF documents into MP3 audiobooks.

The package is organised as small, single-purpose modules:

* ``pdf_reader``       - extract text from PDFs with pypdf
* ``text_processor``   - clean text and split it into chunks
* ``speech_converter`` - turn chunks into MP3 segments with gTTS
* ``audio_manager``    - temp workspace, merging with pydub, safe saving
* ``main``             - command-line interface and orchestration
"""

__version__ = "1.0.0"

__all__ = ["__version__"]
