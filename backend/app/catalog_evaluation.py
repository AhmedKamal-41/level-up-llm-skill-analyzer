"""Exercise production retrieval and ranking with fictional résumés and realistic job text.

Each case runs the normal extraction, retrieval and model selection stages on synthetic text.
An exhaustive cosine-distance sort independently checks the shortlist using the same
query vector that retrieval received. All PostgreSQL transactions are read-only.
The manufacturing case also generates both project briefs. No résumé, guest claim or plan is saved.
Run `python -m app.catalog_evaluation` after importing the production catalog.
"""

import asyncio
import importlib
import json
import re
import uuid
from dataclasses import dataclass

from sqlalchemy import Connection, event, select

from app.catalog_project_evaluation import evaluate_manufacturing_projects
from app.common.errors import PipelineStepError
from app.db.engine import get_engine, get_sessionmaker
from app.llm import embeddings
from app.models import Course, CourseEmbedding, CourseSkill
from app.pipeline_one.state import PipelineState
from app.rag.retriever import build_query_text
from app.rag.role_context import extract_role_context


@dataclass(frozen=True)
class Case:
    name: str
    jd: str
    resume: str
    gap: str
    top_evidence: str
    reject_title: str = ""
    additional_gaps: tuple[str, ...] = ()
    require_all_gaps_in_shortlist: bool = False


DATA_PIPELINES = r"\betl\b|data pipelines?|data engineering|\bairflow\b|\bkafka\b|data warehouse"
SYSTEMS = r"\blinux\b|\bunix\b|hardware|diagnostic|system admin|system tools|embedded system"
SHELL = r"\bbash\b|shell script|command.line"
TESTING = r"\btest(?:ing|s)?\b|\bqa\b|browser automation"

ZT_JD = """Test Software Developer — ZT Systems, Secaucus, NJ | Req R-105519
Help build the manufacturing software behind AI hardware and hyperscale cloud systems.
What you will do
Develop and maintain manufacturing software with an emphasis on scalability, reliability
and security. Define requirements with cross-functional teams, design solutions, and integrate
third-party systems to automate manufacturing processes. Improve code quality and performance.
What you bring
Bachelor's degree in Computer Science, Software Engineering or a related field. Zero to three
years of software development experience. Work with Linux, Windows, system board interfaces
(I2C, PCIe, IPMI, Redfish) and network protocols (TCP/IP, UDP). Program in Python, C/C++/C#,
Java, JavaScript and Shell / Bash script. Understand software design principles and patterns.
Familiarity with manufacturing processes is a plus.
Salary range $82,000–$110,000. Benefits include medical coverage and retirement savings.
ZT builds AI hardware for cloud infrastructure. Equal opportunity employer.
Application tracker: Save this job, sign in and track application status."""

ZT_RESUME = """Fictional candidate. B.S. Computer Science, Software Engineering coursework.
Developed software for manufacturing test stations and validated AI hardware on Linux and Windows.
Diagnosed boards through I2C, PCIe, IPMI and Redfish, and investigated TCP/IP and UDP traffic.
Used Python, C/C++/C#, Java and JavaScript to integrate equipment into a cloud test environment.
Used a portable POSIX shell for diagnostic scripts. Applied software design principles to improve
reliability and maintainability."""

CASES = (
    Case("manufacturing_test", ZT_JD, ZT_RESUME, "bash", SYSTEMS, DATA_PIPELINES),
    Case(
        "data_pipelines",
        """Analytics Engineer
Build ETL data pipelines for a warehouse. Schedule batch ingestion with Apache Airflow,
transform SQL data, and monitor Apache Kafka streams. Write Bash scripts for repeatable loads.
Required skills: SQL, Python, ETL, Apache Airflow, Apache Kafka, Bash.""",
        """Fictional analytics engineer. Built ETL data pipelines for a warehouse, transformed SQL
data with Python, managed Apache Airflow schedules and processed Apache Kafka streams.""",
        "bash",
        DATA_PIPELINES,
    ),
    Case(
        "qa_shell",
        """QA Automation Engineer
Automate browser regression tests and reproduce software defects in Linux. Use Playwright and
Python to run end-to-end tests. Create Bash scripts for repeatable test runs and check failures.
Required skills: Linux, Playwright, Python, Bash.""",
        """Fictional QA automation engineer. Wrote Playwright end-to-end browser regression tests
in Python, reproduced defects on Linux, and analyzed test failures.""",
        "bash",
        rf"{SHELL}|{TESTING}|{SYSTEMS}",
        DATA_PIPELINES,
    ),
    Case(
        "general_software",
        """Software Developer
Implement small application features with a team, review changes, and improve maintainability.
Use Python, Git, and Bash to run routine development commands.
Required skills: Python, Git, Bash, OOP, and system design.""",
        """Fictional software developer. Implemented application features, improved maintainability,
reviewed changes and used Python and Git to develop, test and release software.""",
        "bash",
        SHELL,
        DATA_PIPELINES,
    ),
    Case(
        "dotnet_api",
        """Back-end API Engineer
Build ASP.NET Core web services using REST APIs. Design HTTP request routes, authenticate API
clients and add middleware. Use SQL and C# to implement reliable service endpoints.
Required skills: ASP.NET Core, REST APIs, SQL, C#.""",
        """Fictional API engineer. Implemented ASP.NET Core web services in F#, built REST APIs
with authenticated HTTP routes and middleware and maintained SQL queries for service endpoints.""",
        "csharp",
        r"asp\.net|web[- ]?api|rest(?:ful)? apis?|http apis?|middleware|microservices",
        r"\bunity(?:3d)?\b|\bgame(?:s|play)?\b|selenium|microprocessor",
    ),
    Case(
        "unity_gameplay",
        """Unity Gameplay Developer
Implement player movement and game mechanics in the Unity game engine. Build playable scenes,
prototype interactions and verify collision behavior. Write gameplay scripts in C#.
Required skills: Unity, Git, C#.""",
        """Fictional game developer. Built Unity game scenes and player movement, implemented
game mechanics, prototyped interactions, and tested collision behavior in the Unity game engine.
Used Git for version control on a small production team.""",
        "csharp",
        r"\bunity(?:3d)?\b|gameplay|game (?:development|engine|mechanics|programming|design)",
        r"asp\.net|web[- ]?api|rest(?:ful)? apis?|microservices|selenium|microprocessor",
    ),
    Case(
        "board_interface",
        """Hardware Test Software Developer
Bring up system boards and record sensor readings over I2C. Develop Linux diagnostics in Python
to verify manufacturing test stations and investigate failed boards.
Required skills: I2C, Linux, Python.""",
        """Fictional test engineer. Brought up system boards and investigated sensor readings.
Used Python on Linux to develop diagnostics and maintain manufacturing test stations.""",
        "i2c",
        r"i[²2]c|inter[- ]integrated circuit|microcontroller|embedded|peripheral|sensor|hardware",
        DATA_PIPELINES,
    ),
    Case(
        "qa_browser",
        """QA Automation Engineer
Build browser end-to-end regression tests for an application using Playwright and Python.
Reproduce reported defects on Linux. Validate application changes in a repeatable test suite.
Required skills: Playwright, Python, Linux.""",
        """Fictional QA engineer. Wrote end-to-end browser regression tests in Python, reproduced
defects on Linux, and maintained a repeatable test suite for an application.""",
        "playwright",
        TESTING,
        DATA_PIPELINES,
    ),
    Case(
        "qa_two_frameworks",
        """Browser QA Automation Engineer
Build, debug and maintain end-to-end web application tests in Playwright and Cypress. Migrate
Cypress regression scenarios to Playwright while preserving the existing suite. Use TypeScript and
Git. Required skills: Playwright, Cypress, TypeScript, Git.""",
        """Fictional browser QA automation engineer. Built and debugged end-to-end web application
tests, reproduced a browser regression, and maintained a test suite. Wrote TypeScript and used
Git for code reviews.""",
        "playwright",
        TESTING,
        DATA_PIPELINES,
        additional_gaps=("cypress",),
    ),
    Case(
        "linux_admin_two_gaps",
        """Linux Systems Administrator
Use Bash to automate Linux server administration. Inspect system log files, schedule routine
maintenance, create and manage users, and check disk usage. Use Git to review changes.
Required skills: Linux, Bash, Git.""",
        """Fictional systems administrator. Reviewed changes with Git, inspected system log files
and maintained user accounts.""",
        "linux",
        SYSTEMS,
        DATA_PIPELINES,
        additional_gaps=("bash",),
        require_all_gaps_in_shortlist=True,
    ),
)


def read_only(connection: Connection) -> None:
    connection.exec_driver_sql("SET TRANSACTION READ ONLY")


async def evaluate(case: Case) -> tuple[dict[str, object], uuid.UUID | None]:
    state = PipelineState(
        run_id=uuid.uuid4(), is_guest=True, jd_text=case.jd, resume_text=case.resume
    )
    for stage in ("03_extract_skills", "04_gap_analysis"):
        state = await importlib.import_module(f"app.pipeline_one.{stage}").run(state)

    context = extract_role_context(case.jd)
    gaps = state.missing_ids or []
    # Comparing ranks from two separately generated embeddings makes near-ties flaky.
    query = await embeddings.embed_text(build_query_text(gaps, context))
    retrieval = importlib.import_module("app.pipeline_one.05_retrieve_courses")
    state = await retrieval.run(state, query_vector=query)
    state = await importlib.import_module("app.pipeline_one.06_select_courses").run(state)

    distance = CourseEmbedding.embedding.cosine_distance(query)
    expected_query = (
        select(CourseEmbedding.course_id, distance.label("distance"))
        .where(
            CourseEmbedding.course_id.in_(
                select(CourseSkill.course_id).where(CourseSkill.skill_id.in_(gaps))
            ),
            distance < float("inf"),
        )
        # The expression requires an exact sort and cannot use an approximate HNSW ordering.
        .order_by(distance + 0.0, CourseEmbedding.course_id)
        .limit(5)
    )
    shortlist = state.retrieved_course_ids or []
    ids = [key for key in (state.course_a_id, state.course_b_id) if key]
    async with get_sessionmaker()() as db:
        expected = (await db.execute(expected_query)).all()
        rows = (await db.scalars(select(Course).where(Course.id.in_(shortlist + ids)))).all()
        mappings = (
            await db.execute(
                select(CourseSkill.course_id, CourseSkill.skill_id).where(
                    CourseSkill.course_id.in_(shortlist + ids), CourseSkill.skill_id.in_(gaps)
                )
            )
        ).all()
    coverage: dict[uuid.UUID, set[str]] = {}
    for course_id, skill_id in mappings:
        coverage.setdefault(course_id, set()).add(skill_id)
    by_id = {row.id: row for row in rows}
    courses = [by_id[key] for key in ids if key in by_id]
    errors = []
    if not context.title:
        errors.append("posting title missing from the role context")
    if set(shortlist + ids) - by_id.keys():
        errors.append("retrieval or selection returned an unknown catalog ID")
    order_mismatch = shortlist != [row.course_id for row in expected]
    if order_mismatch:
        errors.append("retrieval did not return the exact five nearest eligible courses in order")
    if len(shortlist) != 5:
        errors.append(f"expected five mapped candidates for this case, received {len(shortlist)}")
    if len(set(ids)) != len(ids) or not set(ids).issubset(shortlist):
        errors.append("picks must be distinct courses from the retrieved shortlist")
    if state.course_selection_method != "model":
        errors.append(f"expected a model decision, received {state.course_selection_method}")
    reasons = state.course_reasons or {}
    if set(reasons) != {str(course_id) for course_id in ids} or not all(
        value.strip() for value in reasons.values()
    ):
        errors.append("expected a model explanation for each selected course")
    expected_gaps = {case.gap, *case.additional_gaps}
    if set(gaps) != expected_gaps:
        errors.append(f"expected gaps {sorted(expected_gaps)}, received {gaps}")
    available = {skill for key in shortlist for skill in coverage.get(key, ())}
    selected = {skill for key in ids for skill in coverage.get(key, ())}
    if case.require_all_gaps_in_shortlist and not expected_gaps.issubset(available):
        errors.append("expected both Linux and Bash to be present in this role's five candidates")
    if case.additional_gaps and selected != available:
        errors.append(f"picks miss available gaps {sorted(available - selected)}")
    if not courses:
        errors.append("no verified course covers the gap")
    else:
        primary = courses[0]
        content = f"{primary.title} {primary.description or ''}"
        if not re.search(case.top_evidence, content, re.I):
            errors.append("first recommendation lacks expected task or transferable skill evidence")
        if case.reject_title and any(re.search(case.reject_title, c.title, re.I) for c in courses):
            errors.append("recommendation specializes in an unrelated job family")
        reported = (state.course_a_covered, state.course_b_covered)
        for course, reported_gaps in zip(courses, reported, strict=False):
            mapped = coverage.get(course.id, set())
            if not mapped or mapped != set(reported_gaps or []):
                errors.append("selected course gap coverage disagrees with the catalog mappings")
    distances = {row.course_id: round(row.distance, 6) for row in expected}
    result: dict[str, object] = {
        "case": case.name,
        "gaps": state.missing_ids,
        "gap_coverage": {
            "status": "full" if selected == expected_gaps else "partial" if selected else "none",
            "covered_by_picks": sorted(selected),
            "missing_from_picks": sorted(expected_gaps - selected),
            "missing_from_shortlist": sorted(expected_gaps - available),
        },
        "job_title": context.title,
        "job_topics": sorted(context.topics),
        "selector": state.course_selection_method,
        "candidates": [
            {
                "title": by_id[key].title,
                "provider": by_id[key].platform,
                "id": by_id[key].external_id,
                "cosine_distance": distances.get(key),
                "gap_skills": sorted(coverage.get(key, ())),
            }
            for key in shortlist
            if key in by_id
        ],
        "picks": [
            {
                "provider": course.platform,
                "id": course.external_id,
                "title": course.title,
                "role_topics": (state.course_role_topics or {}).get(str(course.id), []),
                "reason": reasons.get(str(course.id)),
                "gap_skills": sorted(coverage.get(course.id, ())),
            }
            for course in courses
        ],
        "errors": errors,
    }
    if order_mismatch:
        result["cosine_mismatch"] = {
            "retrieved_ids": [str(key) for key in shortlist],
            "expected": [
                {"course_id": str(row.course_id), "cosine_distance": row.distance}
                for row in expected
            ],
        }
    if case.name == "manufacturing_test" and not errors:
        projects = await evaluate_manufacturing_projects(state)
        result["projects"] = projects
        if not projects["passed"]:
            errors.append("projects did not preserve résumé strengths and course evidence")
    return result, state.course_a_id


async def main() -> int:
    # Steps 5 and 6 deliberately use their normal, independent DB sessions. Enforce
    # PostgreSQL read-only mode on every transaction this CLI opens.
    engine = get_engine()
    event.listen(engine.sync_engine, "begin", read_only)
    first: dict[str, uuid.UUID | None] = {}
    passed = True
    try:
        for case in CASES:
            try:
                result, first[case.name] = await evaluate(case)
            except PipelineStepError as err:
                result = {"case": case.name, "picks": [], "errors": [err.message]}
                first[case.name] = None
            passed = passed and not result["errors"]
            print("CATALOG_ROLE_CASE", json.dumps(result), flush=True)
        for left, right in (
            ("manufacturing_test", "data_pipelines"),
            ("dotnet_api", "unity_gameplay"),
        ):
            if not first[left] or first[left] == first[right]:
                print(f"CATALOG_ROLE_FAILURE identical or absent first pick for {left} vs {right}")
                passed = False
    finally:
        event.remove(engine.sync_engine, "begin", read_only)
        await engine.dispose()
    print(f"CATALOG_ROLE_EVALUATION cases={len(CASES)} passed={passed}", flush=True)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
