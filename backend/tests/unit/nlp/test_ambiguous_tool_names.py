import pytest

from app.nlp.matcher import extract_skill_ids


@pytest.mark.parametrize(
    ("skill_id", "technical", "ordinary"),
    [
        ("hashicorp-packer", "Produced machine images using packer.", "Night warehouse packer."),
        ("curl", "Fetched the feed with curl --fail.", "Taught the barbell curl."),
        ("sigstore-cosign", "Use cosign verify on release.", "Would cosign a student loan."),
        ("apache-parquet", "Persist the events as parquet.", "Refinished the oak parquet floor."),
        ("celery", "We schedule Django tasks with celery.", "Please dice the celery."),
        ("oban", "Configure Oban for background jobs.", "The ferry departed Oban, Scotland."),
        ("rest-assured", "API tests run under rest assured.", "Clients can rest assured."),
        ("core-data", "Implemented persistence with core data.", "Maintain our core data assets."),
        (
            "accessibility-insights",
            "Ran FastPass in accessibility insights.",
            "Gathered accessibility insights from participants.",
        ),
        (
            "great-expectations",
            "Use Great Expectations for data validation.",
            "Discussed Great Expectations by Charles Dickens.",
        ),
        ("android-espresso", "Run instrumented tests using espresso.", "Ordered an iced espresso."),
        ("apple-voiceover", "Tested navigation on iOS with VoiceOver.", "Hired a voiceover actor."),
        ("posit-shiny", "Use shiny for reactive reports.", "Polished the shiny surface."),
        (
            "google-lighthouse",
            "Track web performance with Lighthouse.",
            "Saw the lighthouse keeper.",
        ),
        ("retrofit-for-android", "Our Kotlin app uses retrofit.", "Retrofit office lighting."),
    ],
)
def test_domain_distinguishes_the_bare_name(skill_id: str, technical: str, ordinary: str) -> None:
    assert skill_id in extract_skill_ids(technical)
    assert skill_id not in extract_skill_ids(ordinary)


def test_lists_commands_and_qualified_names() -> None:
    text = "Packer / Terraform, curl. Tools: cosign. Python / Oban."
    assert {"hashicorp-packer", "curl", "sigstore-cosign", "oban"} <= extract_skill_ids(text)
    assert "curl" in extract_skill_ids("Ran curl https://example.org.")
    assert "hashicorp-packer" in extract_skill_ids("Invoke packer validate provision.pkr.hcl.")
    assert {"core-data", "rest-assured", "accessibility-insights"} <= extract_skill_ids(
        "Core Data. REST Assured. Accessibility Insights."
    )
    assert {"hashicorp-packer", "apache-parquet", "sigstore-cosign"} <= extract_skill_ids(
        "HashiCorp\nPacker. Apache Parquet floors. Sigstore Cosign a loan."
    )


def test_context_stays_with_its_own_occurrence() -> None:
    assert extract_skill_ids("Pack the cucumber and celery separately.") == set()
    assert extract_skill_ids("Ran Cucumber tests written in Gherkin.") == {
        "cucumber-bdd",
        "gherkin",
    }
    assert "curl" not in extract_skill_ids("Used shell. Taught curl.")
    assert "oban" not in extract_skill_ids("Elixir\nBased in Oban")
    assert "android-espresso" not in extract_skill_ids("Worked on Android; served espresso.")
    assert "hashicorp-packer" not in extract_skill_ids("Terraform, warehouse packer.")
    assert "sigstore-cosign" not in extract_skill_ids("Tools: cosign a lease.")
    assert "apache-parquet" in extract_skill_ids("Refinished parquet floors, then read Parquet.")


@pytest.mark.parametrize(
    ("mention", "expected"),
    [
        ("SQL joins", {"sql", "sql-joins"}),
        ("sql join operations", {"sql", "sql-joins"}),
        ("SQL\nwindow functions", {"sql", "sql-window-functions"}),
        ("left join", {"sql-joins"}),
        ("window functions", {"sql-window-functions"}),
        ("MySQL joins", {"mysql"}),
    ],
)
def test_sql_techniques_preserve_an_explicit_language(mention: str, expected: set[str]) -> None:
    assert extract_skill_ids(mention) == expected


@pytest.mark.parametrize(
    ("sentence", "is_tool"),
    [
        ("Used Great Expectations to flag incomplete batches.", True),
        ("Using Great Expectations to define completeness checks.", True),
        ("We integrated Great Expectations into release checks.", True),
        ("The Great Expectations library caught a duplicated record.", True),
        ("Students used Great Expectations to compare two fictional characters.", False),
        ("Used Great Expectations to teach a class about Dickens.", False),
        ("Our sponsors have great expectations for the new workflow.", False),
        ("The project is called Great Expectations.", False),
    ],
)
def test_great_expectations_needs_evidence_of_tool_use(sentence: str, is_tool: bool) -> None:
    assert ("great-expectations" in extract_skill_ids(sentence)) is is_tool
