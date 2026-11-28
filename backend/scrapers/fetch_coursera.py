"""Build a reviewable SkillBridge manifest from public Coursera course pages or Course JSON-LD.

From backend/: python scrapers/fetch_coursera.py --help. No accounts, API keys, or DB required.
"""

import argparse
import gzip
import json
import re
import sys
import tempfile
import time
import unicodedata
import urllib.robotparser
from collections import Counter
from datetime import UTC, date, datetime
from html import unescape
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

ORIGIN = "https://www.coursera.org"
AGENT = "SkillBridge-Catalog/1.0"
TAXONOMY = Path(__file__).resolve().parents[1] / "data/taxonomy/skills.json"
MAX_PAGE = 8 * 1024 * 1024
JSONLD = re.compile(
    r'<script\b[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S
)
STATE = re.compile(r"window\.__APOLLO_STATE__\s*=\s*")
FREE_ANSWER = re.compile(
    r"^(?:no[,.:!\s]+)?(?:all features of this course|all course materials) "
    r"are (?:available )?for free[.!]?$",
    re.I,
)
# Course-level subjects excluded from this technical catalog.
OUT_OF_SCOPE = re.compile(
    r"\b(?:penetration testing|pentest(?:ing)?|hacking|hackers?|offensive security|"
    r"red team|exploit development|malware development|vulnerability exploitation|"
    r"clinical|clinicians?|healthcare|public health|medical|marketing|sales foundations|"
    r"business leaders|executives?)\b",
    re.I,
)
# Short, distinctive technologies with no safe fallback to ordinary English words.
TECHNICAL_NAMES = """ansible airflow arduino assembly bash bigquery blazor cassandra cisco clang
clojure cobol cpp csharp cypress dart databricks dbt devops django docker dockerfile dynamodb
elasticsearch elt etl fastapi figma flask flutter fpga git github gitlab gke grafana graphql
grpc html i2c ipmi java javascript jenkins jquery json junit jupyter-notebook kafka keras
kotlin kubernetes langchain linux lua matlab microservices mlops mongodb mqtt mysql neo4j
nginx node-js nosql numpy pandas pcie php playwright postgresql postman powershell prometheus
pytest python pytorch r react-native redis redfish rest-api rstudio rust scala scikit-learn
selenium shell-script snowflake spark sql sqlite swift systemverilog tcp tcp-ip tensorflow
terraform typescript udp unix unix-shell verilog vhdl vmware wireshark xml yaml"""
TEXT_SKILLS = frozenset(TECHNICAL_NAMES.split())
# Only technical synonyms with the same meaning. Generic taxonomy aliases such as 'together',
# 'graph database', 'project management', and 'lambda' are unsuitable as evidence of a product.
SYNONYMS = {
    "c": ["C programming", "C language", "Embedded C", "Programming in C"],
    "cpp": ["C++"],
    "csharp": ["C#"],
    "rust": ["Rust programming", "programming in Rust"],
    "swift": ["Swift programming", "SwiftUI"],
    "microsoft-excel": ["Excel spreadsheets", "Excel workbooks"],
    "r": ["R programming", "R language", "Programming in R"],
    "go": ["Golang", "Go programming"],
    "javascript": ["JavaScript"],
    "node-js": ["Node.js", "NodeJS"],
    "react": ["ReactJS", "React.js", "React components", "React hooks"],
    "vue-js": ["Vue.js", "VueJS"],
    "data-analysis": ["data analytics"],
    "ci-cd": ["CI/CD", "continuous integration"],
    "machine-learning": ["machine learning"],
    "large-language-models": ["large language model", "LLMs"],
    "aws": ["AWS", "Amazon Web Services"],
    "microsoft-azure": ["Microsoft Azure", "Azure"],
    "google-cloud": ["Google Cloud", "GCP"],
    "red-hat-enterprise-linux": ["RHEL"],
    "apache-spark": ["Apache Spark", "PySpark"],
    "apache-kafka": ["Apache Kafka", "Kafka"],
    "apache-airflow": ["Apache Airflow", "Airflow"],
    "microsoft-power-bi": ["Power BI"],
    "etl": ["ETL", "Extract, Transform, Load", "Extract Transform and Load"],
    "elt": ["ELT", "Extract, Load, Transform"],
    "test-driven-development": ["TDD"],
    "software-testing": [
        "software quality assurance",
        "API testing",
        "ETL testing",
        "functional testing",
        "unit testing",
        "browser testing",
    ],
    "test-automation": [
        "automated testing",
        "automation testing",
        "automate API tests",
        "automated software tests",
    ],
    "embedded-systems": ["embedded system", "embedded software"],
    "unix-shell": ["shell scripting", "Linux shell"],
    "shell-script": ["shell scripts"],
    "computer-networking": ["computer networks", "network protocols", "network administration"],
    "fpga": ["FPGAs", "field-programmable gate array"],
    "i2c": ["I²C", "inter-integrated circuit"],
    "pcie": ["PCI Express"],
    "ipmi": ["intelligent platform management interface"],
    "tcp-ip": ["TCP/IP", "TCP-IP", "internet protocol suite"],
    "tcp": ["transmission control protocol"],
    "udp": ["user datagram protocol"],
    "restful-api": ["REST API", "REST APIs"],
    "postgresql": ["Postgres"],
    "html": ["HTML5"],
    "css": ["CSS3"],
    "database-design": ["database design"],
}
# These labels appear as incidental suggestions on otherwise unrelated catalog pages.
NEED_CORROBORATION = {
    "react-native",
    "a-b-testing",
    "neo4j",
    "microsoft-excel",
    "microsoft-project",
    "oracle-cloud",
}
AMBIGUOUS = {
    "go",
    "r",
    "c",
    "less",
    "shell",
    "instructor",
    "rollup",
    "render",
    "together-ai",
    "react",
    "processing",
    "rust",
    "swift",
    "assembly",
    "spring",
}


def clean(value):
    return " ".join(unescape(re.sub("<[^>]*>", " ", str(value or ""))).split())


def norm(value):
    return unicodedata.normalize("NFKC", clean(value)).casefold()


def canonical(url):
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or parts.netloc != "www.coursera.org"
        or parts.query
        or parts.fragment
    ):
        raise ValueError(f"Expected a canonical https://www.coursera.org/learn/ URL, got {url}")
    if not re.fullmatch(r"/learn/[a-z0-9][a-z0-9-]*/?", parts.path):
        raise ValueError(f"Expected an individual course, got {url}")
    return ORIGIN + parts.path.rstrip("/")


def public_objects(value):
    if isinstance(value, list):
        for item in value:
            yield from public_objects(item)
    elif isinstance(value, dict):
        yield value
        yield from public_objects(value.get("@graph", []))


def free_faq(objects):
    for page in objects:
        if page.get("@type") != "FAQPage":
            continue
        for item in page.get("mainEntity", []):
            question = norm(item.get("name"))
            answer = clean((item.get("acceptedAnswer") or {}).get("text"))
            if question == "do i need to pay for this course?" and FREE_ANSWER.search(answer):
                return True
    return False


def page_record(page, url):
    blocks = [json.loads(match[1]) for match in JSONLD.finditer(page)]
    objects = list(public_objects(blocks))
    # Both public layouts describe the same course. The page model also exposes the lesson
    # names and launch date. Nothing outside this course's own material graph is used.
    match = STATE.search(page)
    if match:
        tree, _ = json.JSONDecoder().raw_decode(page[match.end() :])
        for item in tree.values():
            if not isinstance(item, dict) or item.get("__typename") != "DescriptionPage_CoursePage":
                continue
            if item.get("slug") != url.rsplit("/", 1)[1]:
                continue
            if item.get("courseStatus") != "LAUNCHED":
                raise ValueError(f"Course is not currently published: {url}")
            if not re.search(
                r'<link\b[^>]*rel=["\']canonical["\'][^>]*href=["\']' + re.escape(url) + r'/?["\']',
                page,
                re.I,
            ):
                raise ValueError(f"Unexpected canonical URL for {url}")

            def refs(values):
                return [tree[ref["__ref"]] for ref in (values or []) if ref.get("__ref") in tree]

            material = item.get("material") or {}
            weeks = refs(material.get("weeks"))
            course = {
                "@type": "Course",
                "@id": url,
                "name": item.get("name"),
                "inLanguage": item.get("primaryLanguages"),
                "provider": {
                    "name": ", ".join(ref.get("name", "") for ref in refs(item.get("partners")))
                },
                "about": [ref.get("name", "") for ref in refs(item.get("skillTags"))],
                "teaches": [
                    clean(x.get("cmlValue")) for x in item.get("cmlLearningObjectives", [])
                ],
                "syllabusSections": [{"name": w.get("name")} for w in weeks],
                "hasCourseInstance": [{"courseWorkload": material.get("totalDuration")}],
                "educationalLevel": item.get("difficultyLevel"),
                "datePublished": item.get("launchedAt"),
            }
            lessons = [
                lesson.get("name", "") for week in weeks for lesson in refs(week.get("lectures"))
            ]
            return course, free_faq(objects), lessons
    for item in objects:
        if item.get("@type") == "Course" and item.get("@id", "").rstrip("/") == url:
            return item, free_faq(objects), []
    raise ValueError(f"No matching published Course record at {url}")


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(opener, url):
    req = Request(url, headers={"User-Agent": AGENT, "Accept-Encoding": "gzip"})
    with opener.open(req, timeout=25) as response:
        stream = (
            gzip.GzipFile(fileobj=response)
            if response.headers.get("Content-Encoding") == "gzip"
            else response
        )
        data = stream.read(MAX_PAGE + 1)
    if len(data) > MAX_PAGE:
        raise ValueError(f"Page exceeded the supported size at {url}")
    return data.decode("utf-8")


def live_records(path, delay):
    urls = sorted({canonical(s.strip()) for s in path.read_text().splitlines() if s.strip()})
    opener = build_opener(NoRedirects())
    rules = urllib.robotparser.RobotFileParser()
    rules.parse(fetch(opener, ORIGIN + "/robots.txt").splitlines())
    for index, url in enumerate(urls):
        if not rules.can_fetch(AGENT, url):
            raise ValueError(f"Provider robots rules disallow {url}")
        if index:
            time.sleep(delay)
        yield page_record(fetch(opener, url), url)


def skill_matcher(taxonomy):
    exact = {}
    patterns = {}
    for row in taxonomy:
        key = row["id"]
        label = norm(row["canonical_name"])
        if key not in {"instructor", "less", "rollup"}:
            exact[label] = key
        names = list(SYNONYMS.get(key, []))
        if (key in TEXT_SKILLS or " " in label) and key not in AMBIGUOUS:
            names.append(label)
        if not names:
            continue
        phrases = sorted({norm(s) for s in names}, key=len, reverse=True)
        suffix = r"(?![\w+#])" if key != "tcp" else r"(?![\w+#]|\s*[/\-]\s*ip\b)"
        patterns[key] = re.compile(
            r"(?<![\w.])(?:" + "|".join(map(re.escape, phrases)) + ")" + suffix
        )
    return exact, patterns


def identify_skills(matcher, title, topics, sections, objectives, lessons):
    exact, patterns = matcher
    weights = Counter()
    for topic in topics:
        mentioned = re.sub(
            r"\s+\((?:programming language|software|scripting language|operating system)\)$",
            "",
            norm(topic),
        )
        key = exact.get(mentioned)
        if key and key not in NEED_CORROBORATION:
            weights[key] = 75
    content = norm(" ".join([*sections, *objectives]))
    named_topics = norm(" ".join(topics))
    title = norm(title)
    for key, pattern in patterns.items():
        in_title = bool(pattern.search(title))
        if key == "microsoft-excel" and re.search(r"\bexcel\b", title):
            in_title = True
        taught = bool(pattern.search(content))
        listed = bool(pattern.search(named_topics))
        if key in NEED_CORROBORATION and not (in_title or taught):
            continue
        score = 240 * in_title + 48 * listed + 35 * taught
        if key in {"i2c", "pcie", "tcp-ip", "tcp", "udp", "redfish", "ipmi"} and any(
            pattern.search(norm(s)) for s in lessons
        ):
            score += 110
        if score:
            weights[key] += score
    return sorted(weights, key=lambda k: (-weights[k], k))[:11]


def names(values):
    if isinstance(values, (dict, str)):
        values = [values]
    return [clean(x.get("name") if isinstance(x, dict) else x) for x in values or [] if x]


def normalize(course, full_free, lessons, verified, matcher, labels):
    url = canonical(course.get("@id", ""))
    languages = course.get("inLanguage", [])
    languages = [languages] if isinstance(languages, str) else languages
    if not any(norm(lang) in ("en", "en-us", "en-gb", "english") for lang in languages or []):
        return None
    title = clean(course.get("name"))
    topics = names(course.get("about"))
    sections = names(course.get("syllabusSections"))
    objectives = names(course.get("teaches"))
    if not title or OUT_OF_SCOPE.search(" ".join([title, *sections, *objectives])):
        return None
    tags = identify_skills(matcher, title, topics, sections, objectives, lessons)
    if not tags:
        return None
    provider = ", ".join(names(course.get("provider")))
    subject_names = list(dict.fromkeys([*topics, *(labels[t] for t in tags)]))[:5]
    description = (
        (provider + " covers " if provider else "Course topics include ")
        + ", ".join(subject_names)
        + "."
    )
    modules = [
        s.rstrip(".!?") for s in sections if 1 < len(s.split()) <= 9 and norm(s) != norm(title)
    ]
    if modules:
        description += " Modules include " + " and ".join(modules[:2]) + "."
    row = {
        "platform": "coursera",
        "external_id": url.rsplit("/", 1)[1],
        "url": url,
        "title": title,
        "description": description,
        "skill_tags": tags,
        "source_url": url,
        "verified_at": verified.isoformat(),
    }
    level = norm(course.get("educationalLevel"))
    if level in {"beginner", "intermediate", "advanced"}:
        row["level"] = level
    instances = course.get("hasCourseInstance") or []
    instances = [instances] if isinstance(instances, dict) else instances
    for instance in instances:
        match = re.fullmatch(
            r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", str(instance.get("courseWorkload", ""))
        )
        if match:
            hours, minutes, seconds = (int(x or 0) for x in match.groups())
            workload = round(hours + minutes / 60 + seconds / 3600, 2)
            if workload > 0:
                row["duration_hours"] = workload
                break
    published = str(course.get("datePublished") or "")[:10]
    if re.fullmatch(r"\d{4}-\d\d-\d\d", published) and date.fromisoformat(published) <= verified:
        row.update(release_date=published, release_source_url=url)
    if full_free:
        row.update(access_type="free", access_source_url=url)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--urls", type=Path, help="One canonical public course URL per line")
    group.add_argument(
        "--jsonld", type=Path, help="Saved public Course JSON-LD object, graph, or array"
    )
    parser.add_argument(
        "--verified-at",
        type=date.fromisoformat,
        help="Date the offline snapshot was verified at its source",
    )
    parser.add_argument("--output", required=True, type=Path, help="Output manifest for review")
    parser.add_argument(
        "--delay", type=float, default=1.0, help="Seconds between live course requests (default 1)"
    )
    args = parser.parse_args()
    if args.delay < 0 or bool(args.jsonld) != bool(args.verified_at):
        parser.error("Use --verified-at exclusively with --jsonld and a nonnegative delay.")
    if args.output.resolve() in {p.resolve() for p in [args.urls, args.jsonld, TAXONOMY] if p}:
        parser.error("Choose an output file separate from the input.")
    if args.jsonld:
        # A standalone Course JSON-LD offer does not verify free access to all materials.
        records = (
            (x, False, [])
            for x in public_objects(json.loads(args.jsonld.read_text()))
            if x.get("@type") == "Course"
        )
    else:
        records = live_records(args.urls, args.delay)
    verified = args.verified_at or datetime.now(UTC).date()
    if verified > datetime.now(UTC).date():
        parser.error("A source verification date cannot be in the future.")
    taxonomy = json.loads(TAXONOMY.read_text())
    matcher = skill_matcher(taxonomy)
    labels = {row["id"]: row["canonical_name"] for row in taxonomy}
    result = {}
    count = 0
    for course, free, lessons in records:
        count += 1
        row = normalize(course, free, lessons, verified, matcher, labels)
        if row:
            if row["url"] in result and result[row["url"]] != row:
                raise ValueError(f"Conflicting records for {row['url']}")
            result[row["url"]] = row
    if not result:
        raise ValueError("No eligible English technical courses matched the taxonomy.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Preserve the previous file if fetching, normalization, or writing fails.

    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=args.output.parent, delete=False
    ) as f:
        tmp = Path(f.name)
        try:
            json.dump([result[url] for url in sorted(result)], f, indent=2, ensure_ascii=False)
            f.write("\n")
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(args.output)
    finally:
        tmp.unlink(missing_ok=True)
    print(
        f"{len(result)} distinct eligible courses from {count} source records. Wrote {args.output}"
    )


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        sys.exit(str(error))
