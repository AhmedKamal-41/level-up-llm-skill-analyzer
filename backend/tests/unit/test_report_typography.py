"""Stored reports and newly generated prose use the same display punctuation."""

from uuid import uuid4

from app.schemas.analyze import RunStatusResponse


def test_saved_plan_normalizes_prose_and_preserves_source_fields() -> None:
    dash = "\u2014"
    document = (
        f"## Inspect{dash}compare\nUse [the{dash}guide](../docs/setup{dash}guide) "
        f"and run `tool{dash}name`.\n\n```python\nprint('a{dash}b')\n```"
    )
    raw_jd = f"Build APIs {dash} from scratch."
    course_url = f"https://example.org/lesson{dash}one"
    stored = {
        "id": uuid4(),
        "created_at": "2026-12-12",
        "fit_score": 50,
        "jd_text": raw_jd,
        "matched_skills": [],
        "missing_skills": [],
        "project_one_md": document,
        "project_two_md": f"```markdown\n{document}\n```",
        "courses": [
            {
                "course_id": uuid4(),
                "rank": 1,
                "title": f"Tools {dash} in practice",
                "provider": "Example",
                "description": "Make builds &mdash; repeatable.",
                "url": course_url,
                "skills_covered": [],
                "selection_reason": f"Practice the material on “build {dash} release”.",
            }
        ],
    }
    response = RunStatusResponse.from_guest(uuid4(), {"status": "completed", "plan": stored})
    assert response.plan is not None
    assert response.plan.jd_text == raw_jd
    assert response.plan.project_one_md == document
    assert response.plan.project_two_md == f"```markdown\n{document}\n```"
    course = response.plan.courses[0]
    assert course.title == "Tools - in practice"
    assert course.description == "Make builds - repeatable."
    assert course.selection_reason == "Practice the material on “build - release”."
    assert course.url == course_url
    assert stored["project_one_md"] == document
