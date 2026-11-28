import importlib
import io
import shutil
import subprocess
import time
from collections.abc import Callable

import pytest
from pypdf import PdfReader, PdfWriter

pdf = importlib.import_module("app.pipeline_one.02_extract_text.pdf")


def test_scanned_page_with_a_page_number_is_read_in_order(
    make_pdf: Callable[[str], bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = PdfWriter()
    for text in ["Python", "Page 2 of 3", "Linux"]:
        writer.add_page(PdfReader(io.BytesIO(make_pdf(text))).pages[0])
    writer.add_blank_page(width=612, height=792)
    stream = io.BytesIO()
    writer.write(stream)
    data = stream.getvalue()

    def recognize(content: bytes, number: int, deadline: float) -> str:
        assert content == data
        assert number == 2
        assert time.monotonic() < deadline
        return "Experience with Docker"

    monkeypatch.setattr(pdf, "_ocr_page", recognize)
    assert pdf.extract_pdf(data).split() == ["Python", "Experience", "with", "Docker", "Linux"]


def test_scan_limit_fails_instead_of_silently_omitting_pages(
    make_pdf: Callable[[str], bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    writer = PdfWriter()
    page = PdfReader(io.BytesIO(make_pdf("1"))).pages[0]
    for _ in range(pdf.MAX_OCR_PAGES + 1):
        writer.add_page(page)
    stream = io.BytesIO()
    writer.write(stream)
    calls = []

    def recognize(content: bytes, number: int, deadline: float) -> str:
        calls.append(number)
        return "Linux"

    monkeypatch.setattr(pdf, "_ocr_page", recognize)
    with pytest.raises(pdf.PdfOcrError, match="more than"):
        pdf.extract_pdf(stream.getvalue())
    assert calls == list(range(1, pdf.MAX_OCR_PAGES + 1))


@pytest.mark.parametrize("error", [FileNotFoundError(), subprocess.TimeoutExpired("ocr", 12)])
def test_ocr_failure_explains_how_to_retry(
    error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(pdf.PdfOcrError, match="text PDF or Word document"):
        pdf._ocr_page(b"sample", 1, time.monotonic() + 1)


@pytest.mark.skipif(
    not (shutil.which("pdftoppm") and shutil.which("tesseract")), reason="OCR tools not installed"
)
def test_real_page_render_and_english_ocr(make_pdf: Callable[[str], bytes]) -> None:
    text = pdf._ocr_page(make_pdf("Python"), 1, time.monotonic() + 12)
    assert text.strip() == "Python"
