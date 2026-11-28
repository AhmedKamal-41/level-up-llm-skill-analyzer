"""Context decisions that change which skills appear in a report."""

import pytest

from app.nlp.evidence_context import EvidenceSide, assessed_skills, evidence_is_affirmative


@pytest.mark.parametrize(
    ("side", "text", "positive", "negative"),
    [
        (
            "resume",
            "Used Python. Another team maintained Selenium; I have never used it.",
            {"python"},
            {"selenium"},
        ),
        (
            "resume",
            "Another team managed Salesforce, and I built our React app.",
            {"react"},
            {"salesforce"},
        ),
        (
            "resume",
            "I have no direct experience with Rust or Go, but I used Python.",
            {"python"},
            {"rust", "go"},
        ),
        (
            "resume",
            "I used Go, not Java. Later I maintained a Java service.",
            {"go", "java"},
            set(),
        ),
        (
            "resume",
            "I used not only SQL but also Python to finish the project.",
            {"sql", "python"},
            set(),
        ),
        (
            "jd",
            "Python is required, Java is not required, SQL is preferred.",
            {"python", "sql"},
            {"java"},
        ),
        (
            "jd",
            "We are retiring Looker, so Looker is not required. Use Power BI.",
            {"microsoft-power-bi"},
            {"looker"},
        ),
        ("jd", "Kotlin is not required but preferred. Java isn't mandatory.", {"kotlin"}, {"java"}),
        ("jd", "Rust is preferred but not mandatory. Docker is a plus.", {"rust", "docker"}, set()),
        (
            "jd",
            "Kotlin and Jetpack Compose for Android. Use Room to save inventory.",
            {"kotlin", "jetpack-compose", "google-android", "android-room"},
            set(),
        ),
        (
            "jd",
            "Use Kotlin in the conference room. Room availability is posted.",
            {"kotlin"},
            {"android-room"},
        ),
        ("resume", "Used Linux without prior experience in Rust.", {"linux"}, {"rust"}),
        ("resume", "I write Python and have never used Go.", {"python"}, {"go"}),
        (
            "jd",
            "Go, Java, and Rust are not required. Build in Python.",
            {"python"},
            {"go", "java", "rust"},
        ),
        ("jd", "This position does not require Java. Python is preferred.", {"python"}, {"java"}),
    ],
)
def test_assessment_context(
    side: EvidenceSide, text: str, positive: set[str], negative: set[str]
) -> None:
    ids = assessed_skills(text, side)
    assert positive <= ids
    assert not negative & ids


def test_proposed_surface_needs_affirmative_evidence() -> None:
    text = "Built a GoLambda integration. Another team maintained LambdaKit. Used KitSync."
    assert evidence_is_affirmative(text, "KitSync", "resume")
    assert not evidence_is_affirmative(text, "Go", "resume")
    assert not evidence_is_affirmative(text, "LambdaKit", "resume")
    assert not evidence_is_affirmative(text, "", "resume")
