# Audiobookify

Audiobookify is a small command-line program that turns a **PDF document into an MP3 audiobook**.
It reads the text of the PDF, cleans it, sends it piece by piece to Google's free text-to-speech
service through [gTTS](https://gtts.readthedocs.io/), and joins the audio into a single MP3 file.

No API keys, accounts or paid services are needed.

> **Please read first**
>
> * **gTTS needs an internet connection.** The speech is generated online by Google Translate's
>   text-to-speech endpoint. Without internet, conversion cannot work.
> * **Scanned PDFs are not supported.** A scanned book is just pictures of pages and contains no
>   text. Reading such files needs OCR (optical character recognition), which is **not included in
>   this version**. Audiobookify will tell you when a PDF has no extractable text.
> * **FFmpeg must be installed separately.** It is a system program, not a pip package, and
>   `ffmpeg` and `ffprobe` must be available on your `PATH` (see [Installing FFmpeg](#4-install-ffmpeg)).

---

## Table of contents

1. [Features](#features)
2. [Architecture](#architecture)
3. [Requirements](#requirements)
4. [Installation](#installation)
5. [Usage](#usage)
6. [Command-line options](#command-line-options)
7. [Where files are written](#where-files-are-written)
8. [Troubleshooting](#troubleshooting)
9. [Limitations](#limitations)
10. [Running the tests](#running-the-tests)
11. [Integration testing](#integration-testing-manual)
12. [License](#license)

---

## Features

* Extracts text from every page of a PDF, in the original page order.
* Copes with empty pages, corrupted files and password-protected files, with clear messages.
* Detects PDFs without text (scans) and explains that OCR is needed.
* Cleans the text (joins wrapped lines, repairs words hyphenated at line ends, removes control
  characters, expands ligatures such as "fi") while keeping punctuation.
* Splits long text into chunks of a configurable size, preferring paragraph, then sentence, then
  word boundaries. **No text is silently dropped.**
* Converts each chunk with gTTS in any supported language, retrying on temporary network problems.
* Stores intermediate audio in a temporary directory that is always deleted, even after errors.
* Merges the segments in the correct order into one MP3 with pydub.
* Writes the final file safely (temporary file first, then moved into place) and **never overwrites
  an existing file without confirmation**.
* Shows progress messages and prints the exact output location on success.
* Writes a rotating log file to `logs/` (document text is never logged).

## Architecture

```
Audiobookify/
├── src/audiobookify/
│   ├── __init__.py          Package marker and version
│   ├── __main__.py          Enables `python -m audiobookify`
│   ├── main.py              CLI parsing, logging setup and workflow orchestration
│   ├── pdf_reader.py        PDF validation and page-by-page text extraction (pypdf)
│   ├── text_processor.py    Text normalisation and chunk splitting
│   ├── speech_converter.py  Text chunk -> MP3 segment using gTTS (with retries)
│   ├── audio_manager.py     Temp workspace, FFmpeg check, merging (pydub), safe saving
│   ├── config.py            Defaults, limits and folder locations
│   └── exceptions.py        Custom exception classes
├── tests/                   pytest suite (no internet or FFmpeg needed for the unit tests)
├── input/  output/  logs/   Working folders (kept in Git with .gitkeep files)
├── requirements.txt  pytest.ini  .gitignore  .env.example  LICENSE  README.md
```

The workflow, orchestrated by `main.py`:

```
validate PDF -> validate language -> resolve output path + overwrite check -> check FFmpeg
   -> extract text (pdf_reader) -> normalise + chunk (text_processor)
   -> [temporary folder] gTTS per chunk (speech_converter) -> merge + save (audio_manager)
```

Dependencies only point one way (`main` uses the others; the others never import `main`), so there
are no circular imports.

## Requirements

* **Python 3.11 or newer** (check with `python --version`)
* **FFmpeg** (system program, with `ffmpeg` and `ffprobe` on `PATH`)
* **An internet connection** while converting
* Python packages from `requirements.txt`: `pypdf`, `gTTS`, `pydub` and `pytest` (for testing)

## Installation

### 1. Install Python

Download Python 3.11+ from <https://www.python.org/downloads/>. On Windows, tick **"Add python.exe
to PATH"** in the installer. On macOS you can use `brew install python`; on Debian/Ubuntu
`sudo apt install python3 python3-venv python3-pip`.

### 2. Open a terminal in the project folder

```bash
cd path/to/Audiobookify
```

### 3. Create and activate a virtual environment

**Windows (PowerShell):**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell refuses with an "execution of scripts is disabled" message, run this once and retry:

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

**macOS / Linux:**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Your prompt should now start with `(.venv)`.

### 4. Install FFmpeg

FFmpeg is a separate program that pydub uses to decode and encode MP3 audio.

| System | Command |
| --- | --- |
| Windows (winget) | `winget install Gyan.FFmpeg` (or `winget install ffmpeg`) |
| Windows (Chocolatey) | `choco install ffmpeg` |
| Windows (manual) | Download a build from <https://ffmpeg.org/download.html>, unzip it, and add its `bin` folder to your `PATH` |
| macOS (Homebrew) | `brew install ffmpeg` |
| Debian / Ubuntu | `sudo apt install ffmpeg` |
| Fedora | `sudo dnf install ffmpeg` (may need the RPM Fusion repository) |

**Close and reopen your terminal** afterwards, then verify:

```bash
ffmpeg -version
ffprobe -version
```

Both commands must print version information.

### 5. Install the Python dependencies

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 6. Tell Python where the source code is

The code uses the "src layout", so the `src` folder must be on Python's module search path. The
documented way to do that is the `PYTHONPATH` environment variable. Set it **in every new terminal**
before running the program (run these from the project root):

**Windows (PowerShell):**

```powershell
$env:PYTHONPATH = "src"
```

**macOS / Linux:**

```bash
export PYTHONPATH=src
```

(Alternatively, prefix a single command: `PYTHONPATH=src python -m audiobookify --help` on
macOS/Linux.) The test suite does not need this step because `pytest.ini` configures the path.

Check that everything works:

```bash
python -m audiobookify --help
```

## Usage

Put a PDF into the `input/` folder (or use any path on your computer; PDFs may live outside the
project) and run, from the project root:

```bash
python -m audiobookify input/book.pdf
python -m audiobookify input/book.pdf --output my_book.mp3
python -m audiobookify input/book.pdf --lang en
python -m audiobookify input/book.pdf --chunk-size 4000
python -m audiobookify --help
```

Other examples:

```bash
# Spanish audiobook, written to an explicit folder that is created if needed
python -m audiobookify "C:\Users\me\Documents\libro.pdf" --lang es --output "D:\Audio\libro.mp3"

# Replace an existing audiobook without being asked
python -m audiobookify input/book.pdf --force

# Also print log messages in the terminal
python -m audiobookify input/book.pdf --verbose
```

Typical output:

```
[1/4] Reading PDF: book.pdf
[2/4] Cleaning text and splitting into chunks
      12 chunk(s) to convert
[3/4] Converting text to speech (needs internet)
      Chunk 1/12
      ...
[4/4] Merging audio and saving the MP3
Success! Audiobook saved to: /home/me/Audiobookify/output/book.mp3
```

Long books take time: every chunk is a separate online request.

## Command-line options

| Option | Meaning |
| --- | --- |
| `PDF` (required) | Path to the PDF file. Relative or absolute; may be outside the project. |
| `-o`, `--output FILE` | Output MP3 name or path (see rules below). |
| `-l`, `--lang CODE` | gTTS language code such as `en`, `fr`, `es`, `de`, `pt`, `hi`, `zh-CN` (default `en`). Case-insensitive. |
| `-c`, `--chunk-size N` | Maximum characters per chunk, from 100 to 5000 (default 4000). Smaller values mean more, shorter requests. |
| `-f`, `--force` | Overwrite an existing output file without asking. |
| `-v`, `--verbose` | Also print log messages to the terminal. |
| `--version` | Show the version. |
| `-h`, `--help` | Show help. |

**Output path rules**

* No `--output`: `output/<pdf name>.mp3`.
* A bare name such as `my_book.mp3`: saved in the `output/` folder.
* A path containing folders (`results/my_book.mp3`, `~/Audio/my_book.mp3`, absolute paths): used as
  given (relative paths are relative to the folder you run the command from). Missing folders are
  created.
* No extension: `.mp3` is added. Any extension other than `.mp3` is rejected.

**Overwrite protection.** If the output file already exists:

* In an interactive terminal you are asked `Overwrite? [y/N]`. Anything except `y`/`yes` cancels.
* When there is no interactive terminal (scripts, cron, pipes) the program stops with an error
  unless you pass `--force`.

**Exit codes:** `0` success, `1` error or cancelled, `2` invalid command-line arguments, `130`
interrupted with Ctrl+C.

**Optional environment variables** (see `.env.example`; none are required):
`AUDIOBOOKIFY_OUTPUT_DIR` (default output folder) and `AUDIOBOOKIFY_LOG_DIR` (log folder).

## Where files are written

| What | Location |
| --- | --- |
| Finished audiobooks | `output/` (or the path you give with `--output`) |
| Logs | `logs/audiobookify.log` (rotating, about 1 MB x 3 files) |
| Temporary audio segments | A system temporary directory (`audiobookify_...`), deleted automatically |

Log files record steps, counts, file names and error types, but never the text of your document.

## Troubleshooting

| Message or symptom | What to do |
| --- | --- |
| `ModuleNotFoundError: No module named 'audiobookify'` | Set `PYTHONPATH` to `src` (installation step 6) and run from the project root. |
| `ModuleNotFoundError: pypdf / gtts / pydub` | Activate your virtual environment and run `python -m pip install -r requirements.txt`. |
| `ffmpeg and ffprobe not found on PATH` | Install FFmpeg (step 4), reopen the terminal, and check `ffmpeg -version`. |
| `No extractable text was found ... scanned document` | The PDF contains images only. Run it through an OCR tool first (for example OCRmyPDF), then use the result. |
| `is password protected` | Remove the password (save an unlocked copy) and try again. |
| `is encrypted and needs the optional 'cryptography' package` | Run `python -m pip install cryptography`, or save an unencrypted copy. |
| `does not look like a valid PDF` / `appears to be corrupted` | The file is damaged or not a real PDF. Re-download it or re-export it from its source. |
| `Could not reach the Google text-to-speech service` | Check your internet connection, VPN, proxy and firewall, then retry. |
| `text-to-speech service returned an error ... rate limiting` | gTTS is a free, unofficial service and may throttle heavy use. Wait a few minutes and retry. |
| `Unsupported language code` | Use a gTTS code such as `en`, `es`, `fr`, `de`, `it`, `pt`, `ru`, `ja`, `ko`, `hi`, `zh-CN`. |
| `Output file already exists ... Use --force` | Choose a new `--output` name or pass `--force`. |
| `Permission denied` / `No permission to write` | Choose a folder you can write to with `--output`. |
| PowerShell "running scripts is disabled" when activating the venv | See the `Set-ExecutionPolicy` command in step 3. |
| Something unexpected | Re-run with `--verbose` and look at `logs/audiobookify.log`. |

## Limitations

* **Internet is required** for text-to-speech. gTTS uses an unofficial Google endpoint that can change,
  throttle or fail without notice, and it provides one voice per language.
* **No OCR.** Scanned or image-only PDFs cannot be converted in this version.
* **Text quality depends on the PDF.** Page numbers, headers, footers, footnotes and multi-column
  layouts are extracted as the PDF stores them and may be read aloud in an odd order. Tables, math
  formulas and figures are not interpreted.
* **Memory use:** pydub loads all audio into memory while merging. Several hours of audio can need
  gigabytes of RAM.
* Passwords for protected PDFs cannot be supplied; only files that open without a password work.
* Chunk boundaries create small natural pauses in the audio.

## Running the tests

From the project root, with the virtual environment active and dependencies installed:

```bash
python -m pytest
```

The unit tests need **no internet, no FFmpeg and no API keys**: gTTS and pydub are mocked, and test
PDFs are generated on the fly in temporary directories. One extra test (marked `ffmpeg`) uses a real
FFmpeg to merge two generated MP3 files; it is skipped automatically if FFmpeg is not installed.

```bash
python -m pytest -v                 # verbose
python -m pytest -m "not ffmpeg"    # skip the real-FFmpeg test
python -m pytest -m ffmpeg          # run only the real-FFmpeg test
python -m pytest tests/test_text_processor.py   # one module
```

(One PDF test uses the `cryptography` package to create an encrypted sample file and is skipped
when that package is not installed.)

## Integration testing (manual)

The automated tests never contact Google. To check the real end-to-end workflow yourself:

1. Make sure internet access works, FFmpeg is installed (`ffmpeg -version`) and `PYTHONPATH` is set.
2. Place a short text-based PDF (one or two pages) at `input/sample.pdf`.
3. Run `python -m audiobookify input/sample.pdf --output sample.mp3 --verbose`.
4. Confirm that `output/sample.mp3` exists and plays correctly and that the words match the PDF.
5. Re-run the same command: it should ask before overwriting (or fail with a `--force` hint if you
   run it non-interactively).
6. Switch your network off and run it again with `--force`: you should see the
   "Could not reach the Google text-to-speech service" message and no leftover temporary files.
7. Try a scanned PDF and a non-PDF file to see the OCR and "not a valid PDF" messages.

## License

Released under the [MIT License](LICENSE). The copyright line in `LICENSE` contains a placeholder
(`[YEAR] [COPYRIGHT HOLDER]`); replace it with your own details before publishing.
