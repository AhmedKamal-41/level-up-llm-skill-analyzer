"""Step 02 logic — staged binary -> clean text, kept as a .txt (design §8 step 2).

Read the staged binary back from R2, parse it (pypdf for PDF, python-docx for DOCX),
normalize the whitespace with the same cleaner the matcher uses, write the .txt to a
permanent content-addressed key, and delete the staging binary so no raw resume is
retained (§11).
"""

import asyncio
import io

from botocore.exceptions import ClientError
from docx import Document

from app.common.errors import PipelineStepError
from app.common.files import detect_document_kind
from app.nlp.text_clean import normalize
from app.storage.r2 import R2Storage

from .pdf import PdfOcrError, extract_pdf
from .schemas import ExtractTextResult

UNREADABLE = "we couldn't read this file — try re-saving as PDF"


async def extract_text(staging_key: str, file_hash: str, storage: R2Storage) -> ExtractTextResult:
    text_key = f"resumes/{file_hash}.txt"
    try:
        data = await storage.get(staging_key)
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "NoSuchKey":
            raise
        # The previous attempt may have deleted the upload before its checkpoint
        # was saved. Deletion only happens after the complete text is written.
        stored = await storage.get(text_key)
        return ExtractTextResult(resume_text=stored.decode("utf-8"), r2_text_key=text_key)

    text = normalize(await asyncio.to_thread(_parse, data))
    if not text:
        # Neither the document reader nor the PDF OCR fallback found usable text.
        raise PipelineStepError(UNREADABLE)

    await storage.put(text_key, text.encode("utf-8"), content_type="text/plain; charset=utf-8")
    await storage.delete(staging_key)
    return ExtractTextResult(resume_text=text, r2_text_key=text_key)


def _parse(data: bytes) -> str:
    kind = detect_document_kind(data)
    try:
        if kind == "pdf":
            return extract_pdf(data)
        if kind == "docx":
            return _parse_docx(data)
    except PdfOcrError as exc:
        raise PipelineStepError(str(exc)) from exc
    except Exception as exc:  # a corrupt/unsupported file that slipped past step 01
        raise PipelineStepError(UNREADABLE) from exc
    raise PipelineStepError(UNREADABLE)


def _parse_docx(data: bytes) -> str:
    document = Document(io.BytesIO(data))
    # XPath returns physical paragraphs in document order. A merged cell spans
    # several grid positions, but its text occurs only once in the XML.
    paragraphs = document.element.body.xpath("w:p | w:tbl//w:tc/w:p")
    return "\n".join(paragraph.text for paragraph in paragraphs)
