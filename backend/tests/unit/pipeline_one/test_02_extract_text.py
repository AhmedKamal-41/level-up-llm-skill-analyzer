"""Step 02 (extract text) — PDF + DOCX happy paths, and the §15 unreadable failure."""

import importlib
import io
import uuid
from unittest.mock import AsyncMock

import pytest
from botocore.exceptions import ClientError
from docx import Document

from app.common.errors import PipelineStepError
from app.pipeline_one.state import PipelineState

extract_step = importlib.import_module("app.pipeline_one.02_extract_text")

FILE_HASH = "deadbeef"


def make_state() -> PipelineState:
    return PipelineState(
        run_id=uuid.uuid4(),
        jd_text="a job description",
        r2_staging_key=f"staging/{uuid.uuid4()}.bin",
        file_hash=FILE_HASH,
    )


async def _stage(r2, key: str, data: bytes) -> None:  # type: ignore[no-untyped-def]
    await r2.put(key, data, content_type="application/octet-stream")


async def test_extracts_docx_text_and_removes_the_binary(make_docx, r2, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    state = make_state()
    await _stage(r2, state.r2_staging_key, make_docx("Python FastAPI Docker"))
    monkeypatch.setattr(extract_step, "get_r2", lambda: r2)

    result = await extract_step.run(state)

    assert "Python FastAPI Docker" in result.resume_text
    assert result.r2_text_key == f"resumes/{FILE_HASH}.txt"
    assert (await r2.get(result.r2_text_key)).decode() == result.resume_text
    with pytest.raises(ClientError):  # staging binary was deleted
        await r2.get(state.r2_staging_key)


async def test_extracts_pdf_text(make_pdf, r2, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    state = make_state()
    await _stage(r2, state.r2_staging_key, make_pdf("Python FastAPI Docker"))
    monkeypatch.setattr(extract_step, "get_r2", lambda: r2)

    result = await extract_step.run(state)

    assert "Python FastAPI Docker" in result.resume_text


async def test_replaying_extraction_after_binary_deletion_restores_saved_text(
    make_docx, r2, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    state = make_state()
    await _stage(r2, state.r2_staging_key, make_docx("Python FastAPI Docker"))
    monkeypatch.setattr(extract_step, "get_r2", lambda: r2)

    completed = await extract_step.run(state)
    replayed = await extract_step.run(state)  # Only the stage 1 checkpoint survived.

    assert replayed == completed
    assert replayed.resume_text == "Python FastAPI Docker"


async def test_starting_over_from_the_queue_restores_missing_upload_and_text(
    make_docx, r2, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    ingest_step = importlib.import_module("app.pipeline_one.01_ingest")
    monkeypatch.setattr(ingest_step, "get_r2", lambda: r2)
    monkeypatch.setattr(extract_step, "get_r2", lambda: r2)
    initial = PipelineState(
        run_id=uuid.uuid4(), jd_text="a job description", file_bytes=make_docx("Python")
    )
    completed = await extract_step.run(await ingest_step.run(initial))
    await r2.delete(completed.r2_text_key)

    replayed = await extract_step.run(await ingest_step.run(initial))

    assert replayed == completed
    assert await r2.get(replayed.r2_text_key) == b"Python"


async def test_storage_errors_other_than_a_missing_upload_propagate(r2, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    state = make_state()
    denied = ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")
    get = AsyncMock(side_effect=denied)
    monkeypatch.setattr(r2, "get", get)
    monkeypatch.setattr(extract_step, "get_r2", lambda: r2)

    with pytest.raises(ClientError, match="AccessDenied"):
        await extract_step.run(state)

    get.assert_awaited_once_with(state.r2_staging_key)


async def test_docx_reads_nested_and_merged_cells_in_body_order(r2, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    doc = Document()
    doc.add_paragraph("Experience")
    table = doc.add_table(rows=3, cols=2)
    table.cell(0, 0).merge(table.cell(0, 1)).text = "Board test station"
    table.cell(1, 0).merge(table.cell(2, 0)).text = "Linux"
    cell = table.cell(1, 1)
    cell.text = "Python"
    nested = cell.add_table(rows=1, cols=1)
    nested.cell(0, 0).text = "I²C"
    cell.add_paragraph("Git")
    table.cell(2, 1).text = "Bash"
    doc.add_paragraph("Education")

    data = io.BytesIO()
    doc.save(data)
    state = make_state()
    await _stage(r2, state.r2_staging_key, data.getvalue())
    monkeypatch.setattr(extract_step, "get_r2", lambda: r2)

    result = await extract_step.run(state)
    assert result.resume_text == "Experience Board test station Linux Python I2C Git Bash Education"


async def test_unparseable_file_fails_the_run(r2, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    state = make_state()
    # Looks like a PDF to the magic-byte check but has no valid structure.
    await _stage(r2, state.r2_staging_key, b"%PDF-1.4 this is not really a pdf")
    monkeypatch.setattr(extract_step, "get_r2", lambda: r2)

    with pytest.raises(PipelineStepError, match="couldn't read"):
        await extract_step.run(state)
