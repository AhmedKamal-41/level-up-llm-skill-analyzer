"""Read selectable PDF text and OCR pages that only contain a scan."""

import io
import os
import re
import subprocess
import sys
import threading
import time

from pypdf import PdfReader

# Bound the additional work a scanned upload can trigger. A selectable-text
# document doesn't use this budget. The binaries receive the page via pipes.
MAX_OCR_PAGES = 10
OCR_SECONDS = 30
_RASTER_LONG_SIDE = 2400
_OCR_MEMORY_BYTES = 384 * 1024 * 1024
_OCR_SLOT = threading.Semaphore(1)
_PAGE_NUMBER = re.compile(r"\s*(?:page\s*)?\d+(?:\s*(?:/|of)\s*\d+)?\s*", re.I)


class PdfOcrError(ValueError):
    """Actionable failure when a scan cannot be read completely."""


def _run(command: list[str], data: bytes, deadline: float) -> bytes:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise PdfOcrError("Reading this scan took too long. Try a text PDF or Word document.")
    if sys.platform == "linux":
        # Set the child limit before Poppler opens any embedded image. A thread's
        # Python pre-exec hook would be unsafe in the concurrent worker.
        command = ["prlimit", f"--as={_OCR_MEMORY_BYTES}", "--", *command]
    try:
        return subprocess.run(
            command,
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=min(remaining, 12),
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},
        ).stdout
    except subprocess.TimeoutExpired as exc:
        raise PdfOcrError(
            "Reading this scan took too long. Try a text PDF or Word document."
        ) from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        raise PdfOcrError(
            "We couldn't read this scanned PDF. Try uploading a text PDF or Word document."
        ) from exc


def _ocr_page(pdf: bytes, page_number: int, deadline: float) -> str:
    number = str(page_number)
    image = _run(
        [
            "pdftoppm",
            "-f",
            number,
            "-l",
            number,
            "-singlefile",
            "-gray",
            "-scale-to",
            str(_RASTER_LONG_SIDE),
            "-",
        ],
        pdf,
        deadline,
    )
    return _run(["tesseract", "stdin", "stdout", "-l", "eng"], image, deadline).decode("utf-8")


def extract_pdf(data: bytes) -> str:
    pages = []
    ocr_pages = 0
    deadline = 0.0
    for number, page in enumerate(PdfReader(io.BytesIO(data)).pages, start=1):
        text = page.extract_text() or ""
        # A scan may contain a selectable page number with the résumé in a
        # bitmap. Plain blank pages have no display stream to render.
        if page.get("/Contents") is not None and (
            not any(char.isalnum() for char in text) or _PAGE_NUMBER.fullmatch(text)
        ):
            if not ocr_pages:
                deadline = time.monotonic() + OCR_SECONDS
            if ocr_pages >= MAX_OCR_PAGES:
                raise PdfOcrError(
                    f"This file has more than {MAX_OCR_PAGES} scanned pages. "
                    "Upload a shorter résumé or a PDF with selectable text."
                )
            if not _OCR_SLOT.acquire(timeout=max(0, deadline - time.monotonic())):
                raise PdfOcrError(
                    "The scan reader is busy. Try again or upload a text PDF or Word document."
                )
            try:
                text = _ocr_page(data, number, deadline).strip() or text
            finally:
                _OCR_SLOT.release()
            ocr_pages += 1
        pages.append(text)
    return "\n".join(pages)
