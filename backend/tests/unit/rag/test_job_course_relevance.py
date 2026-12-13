import json
import uuid
from dataclasses import replace
from pathlib import Path

from app.rag.ranker import select_courses
from app.rag.retriever import CandidateCourse
from app.rag.role_context import extract_role_context

ZT = """Test Software Developer - ZT Systems, Secaucus, NJ | Req R-105519
About us
Our parent builds cloud infrastructure and machine learning platforms.
Responsibilities
Develop and maintain manufacturing test software and automate integration of test equipment.
Diagnose Linux and Windows systems and hardware interfaces including I2C, PCIe, IPMI and Redfish.
Validate TCP/IP and UDP communications. Build test tools using Python, C++, C#, Java and Bash.
Bachelor's degree in Computer Science, Software Engineering or a related field.
Benefits
Our professional development budget covers data engineering and ETL courses.
Compensation: $85,000 to $115,000."""
DATA_JOB = """Data Engineer
Build ETL data pipelines for analytics. Schedule jobs in Airflow and publish events using Kafka.
Maintain the Bash scripts that extract and transform event data."""
COURSES_PATH = Path(__file__).resolve().parents[3] / "data" / "catalog"


def candidate(title: str, description: str, tags: set[str]) -> CandidateCourse:
    return CandidateCourse(
        id=uuid.uuid4(),
        external_id=title,
        title=title,
        description=description,
        url="https://example.org/course",
        duration_hours=None,
        skill_ids=frozenset(tags),
    )


def real_etl_course() -> CandidateCourse:
    rows = json.loads((COURSES_PATH / "coursera.json").read_text())
    item = next(r for r in rows if r["external_id"] == "etl-and-data-pipelines-shell-airflow-kafka")
    return candidate(item["title"], item["description"], set(item["skill_tags"]))


def test_zt_role_context_uses_job_title_and_work_instead_of_corporate_boilerplate() -> None:
    role = extract_role_context(ZT)
    assert {"software testing", "hardware systems", "network protocols"} <= role.topics
    assert role.topics.isdisjoint({"data engineering", "cloud infrastructure", "machine learning"})
    assert role.title == "Test Software Developer"
    assert "Test Software Developer" not in role.duties
    assert "manufacturing test" in role.duties
    assert role.text.startswith("Test Software Developer\n")
    assert "Bachelor" not in role.text and "ZT Systems" not in role.text
    assert "Bash" in role.text and "parent" not in role.text and "85,000" not in role.text


def test_course_selector_gets_a_title_when_present_and_duties_without_one() -> None:
    duties = "Build Linux diagnostics for manufacturing test stations."
    role = extract_role_context(
        "Job description\nJob title: Test Software Developer | ZT Systems\n" + duties
    )
    assert role.title == "Test Software Developer"
    assert role.duties == duties
    unlabeled = extract_role_context("Responsibilities\n" + duties)
    assert unlabeled.title == ""
    assert unlabeled.duties == duties


def test_same_bash_gap_different_jobs_keep_the_breadth_pick_and_change_the_second() -> None:
    etl = real_etl_course()
    shell = candidate("Bash scripting essentials", "Write shell scripts with Bash.", {"bash"})
    test = candidate("Bash for hardware test automation", "Validate hardware using Bash.", {"bash"})
    data = extract_role_context(DATA_JOB)
    zt = extract_role_context(ZT)
    shell = replace(shell, retrieval_rank=0)
    etl = replace(etl, retrieval_rank=1)
    test = replace(test, retrieval_rank=2)
    zt_first, zt_second = select_courses([etl, shell, test], ["bash"], role=zt)
    data_first, data_second = select_courses([etl, shell, test], ["bash"], role=data)
    assert zt_first.course == data_first.course == shell
    assert zt_second.course == test and "software testing" in zt_second.role_topics
    assert data_second.course == etl and data_second.role_topics == ("data engineering",)
    only, other = select_courses([etl], ["bash"], role=zt)
    assert only.course == etl and only.role_topics is None and other is None


def test_generic_role_gets_foundation_and_specialist_request_crosses_job_families() -> None:
    generic = extract_role_context(
        "Software Developer\nBuild product features with Python and Bash."
    )
    shell = candidate("Bash fundamentals", "Use data pipelines as sample inputs.", {"bash"})
    etl = real_etl_course()
    first, second = select_courses([etl, shell], ["bash"], role=generic)
    assert first.course == shell and first.role_topics == ()
    assert second.course == etl and second.role_topics is None
    # A test engineer who explicitly builds ETL fixtures needs data engineering too.
    mixed = extract_role_context(ZT.replace("Benefits", "Build ETL fixtures in Airflow.\nBenefits"))
    first, _ = select_courses([etl], ["bash"], role=mixed)
    assert first.course == etl and first.role_topics == ("data engineering",)


def test_general_role_missing_subject_specific_tech_gets_a_direct_subject_course() -> None:
    role = extract_role_context("Software Engineer\nBuild reliable tools for end users.")
    course = candidate(
        "Kubernetes for data engineers", "Deploy batch jobs on Kubernetes.", {"kubernetes"}
    )
    first, _ = select_courses([course], ["kubernetes"], role=role)
    assert first.course == course
    # A course cannot pass the exact gap gate just because its occupation is right.
    first, _ = select_courses([replace(course, title="Software testing")], ["bash"], role=role)
    assert first is None


def test_distinct_catalog_ids_with_same_title_are_used_only_when_needed() -> None:
    first = candidate("Bash: A practical guide", "Write Bash scripts.", {"bash"})
    dup = candidate("BASH \u2014 A Practical Guide", "Scripting with Bash", {"bash"})
    options = select_courses([first, dup], ["bash"])
    assert options[0].course.id != options[1].course.id
    alternative = candidate("Applied Bash", "", {"bash"})
    leader = replace(first, retrieval_rank=0)
    courses = [leader, replace(dup, retrieval_rank=1), replace(alternative, retrieval_rank=2)]
    primary, second = select_courses(courses, ["bash"])
    assert primary.course == leader and second.course.id == alternative.id
    complementary = candidate("BASH: A practical guide", "Bash on Linux.", {"bash", "linux"})
    primary, second = select_courses([first, complementary], ["bash", "linux"])
    assert primary.course == complementary and second.course == first
    distinct = candidate("BASH \u2014 A practical guide", "Bash with Docker.", {"bash", "docker"})
    primary, second = select_courses([complementary, distinct], ["bash", "linux", "docker"])
    assert second and primary.covered != second.covered


def test_semantic_order_differentiates_otherwise_equal_role_matches() -> None:
    role = extract_role_context(ZT)
    top = replace(
        candidate("Z Linux shell scripts for device diagnostics", "", {"bash"}), retrieval_rank=1
    )
    further = replace(candidate("A Unix shell maintenance", "", {"bash"}), retrieval_rank=9)
    first, _ = select_courses([further, top], ["bash"], role=role)
    assert first.course == top


def test_specialist_bash_course_can_fill_coverage_slot_without_role_evidence() -> None:
    marketing = candidate("Bash for digital marketing", "Analyse campaign outcomes.", {"bash"})
    first, second = select_courses([marketing], ["bash"], role=extract_role_context(ZT))
    assert first.course == marketing and first.role_topics is None and second is None


def test_finance_use_case_matches_finance_work_while_generic_python_transfers() -> None:
    finance = candidate("Python for Financial Analysis", "Model financial markets.", {"python"})
    basics = candidate("Python Fundamentals", "Write functions and handle files.", {"python"})
    role = extract_role_context(
        "Financial Analyst\nBuild financial models and perform financial analysis."
    )
    finance = replace(finance, retrieval_rank=1)
    linux = replace(
        candidate("Python for hardware test automation", "", {"python"}), retrieval_rank=2
    )
    primary, secondary = select_courses([finance, basics, linux], ["python"], role=role)
    assert primary.course == basics and secondary.course == finance
    assert secondary.role_topics == ("financial analysis",)
    primary, secondary = select_courses(
        [finance, basics, linux], ["python"], role=extract_role_context(ZT)
    )
    assert primary.course == basics and secondary.course == linux


def test_unclassified_application_can_cover_a_gap_without_passing_as_a_job_match() -> None:
    course = candidate(
        "Python for Clinical Pharmacokinetics", "Read laboratory concentration curves.", {"python"}
    )
    first, second = select_courses([course], ["python"], role=extract_role_context(ZT))
    assert first.course == course and first.role_topics is None and second is None
    applicable = extract_role_context(
        "Research Scientist\nBuild tools for clinical pharmacokinetics."
    )
    assert select_courses([course], ["python"], role=applicable)[0].course == course


def test_general_developer_keeps_linux_as_a_shell_teaching_environment() -> None:
    role = extract_role_context("Software Developer\nBuild product features with Python and Bash.")
    course = candidate(
        "Linux Shell Scripting: A Project-Based Approach to Learning", "", {"bash", "linux"}
    )
    etl = replace(real_etl_course(), retrieval_rank=1)
    first, second = select_courses([etl, course], ["bash"], role=role)
    assert first.course == course and first.role_topics == ()
    assert second.course == etl


def test_linux_environment_in_etl_title_is_not_the_primary_subject() -> None:
    etl = candidate(
        "ETL on Linux with Bash", "Use Bash to build batch data pipelines.", {"bash", "linux"}
    )
    first, second = select_courses([etl], ["bash", "linux"], role=extract_role_context(ZT))
    assert first.course == etl and first.role_topics is None and second is None


def test_shared_csharp_gap_game_and_backend_roles_select_different_subjects() -> None:
    game = candidate(
        "Complete C# Unity Game Developer 3D",
        "Implement game mechanics and player movement using C#.",
        {"csharp"},
    )
    web = candidate(
        "C# APIs with ASP.NET Core",
        "Build RESTful APIs and web services for a backend.",
        {"csharp"},
    )
    basics = candidate("C# fundamentals", "Use loops, functions and types in C#.", {"csharp"})
    backend = extract_role_context(
        ".NET Backend Engineer\nDevelop ASP.NET Core REST APIs and PostgreSQL data access in C#."
    )
    unity = extract_role_context(
        "Unity Game Developer\nBuild player movement and 3D game mechanics using C#."
    )
    game, web = replace(game, retrieval_rank=1), replace(web, retrieval_rank=2)
    first, second = select_courses([basics, game, web], ["csharp"], role=backend)
    assert first.course == basics and second.course == web
    first, second = select_courses([basics, web, game], ["csharp"], role=unity)
    assert first.course == basics and second.course == game


def test_equal_gap_coverage_favors_training_in_more_of_the_actual_job() -> None:
    linux = candidate("Linux shell scripting", "Write Bash commands.", {"bash"})
    diagnostics = candidate(
        "Automation, Scripting & Troubleshooting",
        "Use Bash on Linux to diagnose hardware failures.",
        {"bash"},
    )
    first = candidate("Shell basics", "", {"bash", "python"})
    lead, second = select_courses(
        [linux, diagnostics, first], ["bash", "python"], role=extract_role_context(ZT)
    )
    assert lead.course == first and second.course == diagnostics
    assert set(second.role_topics) == {"systems administration", "hardware systems"}
