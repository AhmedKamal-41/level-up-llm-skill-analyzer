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
        assert kwargs["model"] == "gpt-6-luna"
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


@pytest.mark.parametrize("admission", ["conservative", "literal"])
async def test_only_admits_source_work_products_in_legacy_mode(monkeypatch, admission):
    product = "GlassFin"
    labels = ["release dashboard", "summary", "Service Review", "Marta", "ProcessDraft", product]
    jd = (
        "We used the release dashboard to check a summary in Service Review with Marta. "
        "We created a function called ProcessDraft. We used GlassFin to monitor uptime."
    )

    def answer(data):
        return [
            mention("jd", index, label)
            for index, excerpt in enumerate(data["excerpts"]["jd"])
            for label in labels
            if label in excerpt
        ]

    stub(monkeypatch, answer)
    r = await evidence.discover_skills("", jd, [], [], admission=admission)
    assert r.status == "ok"
    expected = [product] if admission == "conservative" else labels
    assert set(r.jd_ids) == {"evidence:" + name for name in expected}


async def test_recovers_unreported_other_side_using_technical_evidence(monkeypatch):
    stub(monkeypatch, lambda data: [mention("jd", 0, "hdrprobe"), mention("jd", 0, "skeincheck")])
    resume = "I used hdrprobe --headers to inspect redirects. I ran skeincheck --strict in CI."
    jd = "Use the hdrprobe CLI to inspect redirects and the skeincheck CLI to validate builds."
    r = await evidence.discover_skills(resume, jd, [], [])
    assert r.resume_ids == r.jd_ids == ["evidence:hdrprobe", "evidence:skeincheck"]
    legacy = await evidence.discover_skills(resume, jd, [], [], admission="literal")
    assert legacy.resume_ids == []


async def test_peer_side_requires_local_technical_use(monkeypatch):
    stub(monkeypatch, lambda data: [mention("jd", 0, "GlassFin")])
    jd = "Use GlassFin to inspect worker metrics."
    for resume in (
        "I built an adapter for the customer GlassFin.",
        "I used GlassFinPlus. I have never used GlassFin.",
        "I used Python. Another team maintained GlassFin.",
    ):
        r = await evidence.discover_skills(resume, jd, [], [])
        assert r.jd_ids == ["evidence:GlassFin"]
        assert r.resume_ids == []


async def test_named_method_and_product_with_explicit_platform(monkeypatch):
    jd = "We use equivalence partitioning and Apache Storm to check event processing."
    stub(
        monkeypatch,
        lambda data: [
            mention("jd", 0, "equivalence partitioning"),
            mention("jd", 0, "Apache Storm"),
            mention("jd", 0, "event processing"),
        ],
    )
    r = await evidence.discover_skills("", jd, [], [])
    assert r.jd_ids == ["evidence:Apache Storm", "evidence:equivalence partitioning"]
