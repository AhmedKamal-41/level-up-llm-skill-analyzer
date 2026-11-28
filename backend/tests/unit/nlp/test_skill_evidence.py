import asyncio
import json
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.nlp import skill_evidence as evidence
from app.nlp.skill_identity import evidence_name, is_evidence_skill


def stub(monkeypatch, callback):
    async def chat(messages, **kwargs):
        data = json.loads(messages[1]["content"])
        assert kwargs["temperature"] == 0
        assert kwargs["response_format"]["json_schema"]["strict"]
        items = callback(data)
        return SimpleNamespace(text=json.dumps({"findings": items}))

    monkeypatch.setattr(evidence, "chat", chat)


def mention(side, index, term):
    return {"side": side, "index": index, "term": term}


async def test_quotes_source_and_deduplicates_both_sides(monkeypatch):
    def output(data):
        assert data["recognized"]["resume"] == ["Python"]
        excerpts = data["excerpts"]
        assert all(len(line) <= 240 for lines in excerpts.values() for line in lines)
        text = str(excerpts)
        for hidden in ["Example Person", "qa@example.com", "212-555-2010", "OtherKit"]:
            assert hidden not in text
        return [
            mention("resume", 0, "MockDesk"),
            mention("resume", 0, "Python"),
            mention("jd", 0, "MockDesk"),
            mention("jd", 0, "MockDesk"),
            mention("jd", 0, "OOP"),
            mention("jd", 0, "SQL"),  # substring of NoSQL
            mention("jd", 0, "other invented skill"),
            mention("jd", 0, "Postgres"),
            mention("resume", -1, "MockDesk"),
            mention("resume", 2, "OtherKit"),
        ]

    stub(monkeypatch, output)
    out = await evidence.discover_skills(
        "Example Person | qa@example.com | 212-555-2010. I used Python and MockDesk. "
        "Another team maintained OtherKit.",
        "Use mockdesk, Postgres, NoSQL and OOP.",
        ["python"],
        [],
    )
    assert out.status == "ok"
    assert out.resume_ids == ["evidence:MockDesk"]
    assert out.jd_ids == ["evidence:MockDesk", "postgresql"]
    assert is_evidence_skill(out.resume_ids[0])
    assert evidence_name(out.resume_ids[0]) == "MockDesk"
    assert evidence_name("postgresql") == "postgresql"


async def test_rejects_negated_wrong_side_and_longer_product_substrings(monkeypatch):
    stub(
        monkeypatch,
        lambda data: [
            mention("resume", 0, "Java"),
            mention("resume", 0, "C"),
            mention("resume", 0, "React"),
            mention("resume", 0, "AlpineKit"),
            mention("resume", 1, "Selenium"),
            mention("jd", 0, "Selenium"),
            mention("jd", 0, "AlpineKit"),
        ],
    )
    out = await evidence.discover_skills(
        "I used JavaScript, C++ and React Native. I have never used Selenium.",
        "Maintain AlpineKit. Selenium is not required.",
        [],
        [],
    )
    assert out.resume_ids == []
    assert out.jd_ids == ["evidence:AlpineKit"]


async def test_matches_only_documented_acronyms_and_retains_preposed_jd_term(monkeypatch):
    stub(
        monkeypatch,
        lambda data: [
            mention("resume", 0, "Northwind Widget Protocol"),
            mention("jd", 0, "NWP"),
        ],
    )
    r = await evidence.discover_skills(
        "I implemented Northwind Widget Protocol (NWP).", "NWP is required.", [], []
    )
    assert r.resume_ids == r.jd_ids == ["evidence:Northwind Widget Protocol"]
    r = await evidence.discover_skills(
        "I implemented Northwind Widget Protocol.", "NWP is required.", [], []
    )
    assert r.resume_ids != r.jd_ids


@pytest.mark.parametrize("model_error", ["broken-json", "timeout", "ledger"])
async def test_failure_does_not_discard_the_existing_pipeline(monkeypatch, model_error):
    async def fail(*args, **kwargs):
        if model_error == "ledger":
            raise SQLAlchemyError("test ledger unavailable")
        if model_error == "timeout":
            await asyncio.sleep(3)
        return SimpleNamespace(text="not json")

    monkeypatch.setattr(evidence, "chat", fail)
    monkeypatch.setattr(evidence, "TIMEOUT_SECONDS", 0.01)
    r = await evidence.discover_skills(
        "I built a tool with Python.", "Maintain a system.", ["python"], []
    )
    assert r == evidence.EvidenceResult([], [], "failed")


async def test_empty_sources_skip_model_entirely(monkeypatch):
    async def unexpected(*args, **kwargs):
        pytest.fail("No source excerpts should reach the model")

    monkeypatch.setattr(evidence, "chat", unexpected)
    assert await evidence.discover_skills("", "", [], []) == evidence.EvidenceResult(
        [], [], "skipped"
    )
