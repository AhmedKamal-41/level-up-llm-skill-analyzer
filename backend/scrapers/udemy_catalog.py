"""Build recommendation records from the public JSON-LD on Udemy course pages.

From backend/: python -m scrapers.udemy_catalog urls.txt --output refreshed.json
Supply canonical public /course/ URLs, one per line. The source of candidate URLs
for the expanded catalog was https://www.udemy.com/sitemap.xml. Title keywords
only nominate candidates; the course page and English curriculum establish eligibility.
The output contains factual metadata and original topic summaries. Short module names
can identify a course focus when standard topics are insufficient.
"""

import argparse
import html
import json
import re
import time
from collections import Counter
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

from flashtext import KeywordProcessor

from app.nlp.taxonomy import get_all_skills, get_skill_by_id

COURSE_PATH = re.compile(r"/course/([a-z0-9-]+)/?")
JSON_LD = re.compile(
    rb"""<script[^>]+type=["']application/ld\+json["'][^>]*>(.*?)</script>""", re.I | re.S
)
EXCLUDE = re.compile(
    r"\b(?:exploit(?:ation|s)?|penetration test(?:er|ing)?|ethical hack(?:er|ing)?|"
    r"(?:red|purple)[ -]team|offensive security|vulnerability research|malware|"
    r"phishing|ransomware|privilege escalation|hacking|hackers?|buffer overflow|"
    r"zero.day|cyberattacks?|reverse.shell|weapon(?:s|ry|ization)?|bug.bounty|"
    r"SQL.injection|cross.site.scripting|metasploit|payloads?|network intrusion|"
    r"evasion|military|armed combat|pentest(?:ing)?)\b",
    re.I,
)
LEVELS = {
    "Beginner": "beginner",
    "Intermediate": "intermediate",
    "Expert": "advanced",
    "Advanced": "advanced",
}

# Some taxonomy aliases are ordinary English words or names of unrelated tools.
# For course tagging, match distinctive technology names and unambiguous synonyms.
_AMBIGUOUS_NAMES = """
4d al alloy als ant apex apple-ios arc asl assembly astro asymptote ats beef berry boo
bruno carbon cargo charity chef chroma classification click clips clue cool crystal cue
curry cursor d dart dm dock ec eclipse elastic elm eq estuary express factor fancy
fantom fast fire fish flux forth go grace hack harbour hare haystack helm hip ink
insomnia instructor jasmin lean less liquidsoap lit loom m4 mercury meson metal mint
modelica mojo monkey nasl neon neptune new-relic nickel nu nx octave odin opa opal
oracle ox oz p4 pact pan parrot pascal pawn phoenix pike pony postman processing
propeller-spin puppet qt r racket rag railway react reasonligo regression render
replicate ring roc ruby rust sail sas scenic scheme scratch shell sieve slice slim
solidity stan swift swing terra volt whiley yarn zap zig zoom
"""
AMBIGUOUS = frozenset(_AMBIGUOUS_NAMES.split())

# These products need the full name or unmistakable course terminology.
ALIASES = {
    "dotnet": [".NET", "dotnet"],
    "cpp": ["C++", "C plus plus"],
    "csharp": ["C#", "C sharp"],
    "fsharp": ["F#"],
    "go": ["Golang", "Go programming", "Go language"],
    "r": ["R programming", "R language"],
    "c": ["Embedded C", "C programming", "C language", "C code", "C and C++"],
    "bash": ["Bash"],
    "search-engine-optimization": [
        "SEO",
        "search engine optimization",
        "search engine optimisation",
    ],
    "shell-script": ["shell scripting", "shell scripts", "shell script"],
    "tcp-ip": ["TCP/IP", "TCP-IP"],
    "tcp": ["TCP"],
    "udp": ["UDP"],
    "i2c": ["I2C", "I²C", "IIC protocol"],
    "pcie": ["PCI Express", "PCIe", "PCI-E"],
    "ipmi": ["IPMI"],
    "redfish": ["Redfish API", "Redfish protocol", "DMTF Redfish"],
    "embedded-systems": [
        "embedded system",
        "embedded systems",
        "embedded software",
        "embedded programming",
    ],
    "computer-networking": [
        "computer networks",
        "computer networking",
        "network protocols",
        "Cisco Packet Tracer",
        "routing and switching",
    ],
    "computer-architecture": ["computer architecture", "processor architecture"],
    "test-automation": [
        "test automation",
        "automated software testing",
        "automation testing",
        "automated tests",
        "automated testing",
    ],
    "software-testing": ["software testing", "software test", "software quality assurance"],
    "end-to-end-testing": [
        "end-to-end testing",
        "end to end testing",
        "end to end tests",
        "E2E testing",
        "end-to-end tests",
    ],
    "unit-testing": ["unit tests", "unit test", "unit testing"],
    "integration-testing": ["integration tests", "integration testing"],
    "fpga": ["FPGA", "FPGAs"],
    "assembly": ["assembly language", "assembly programming", "assembly code", "inline assembly"],
    "node-js": ["Node.js", "NodeJS"],
    "react": ["React", "ReactJS", "React.js"],
    "vue-js": ["Vue", "Vue.js", "VueJS"],
    "next-js": ["Next.js", "NextJS"],
    "express": ["Express.js", "ExpressJS"],
    "google-android": ["Android"],
    "apple-ios": ["iOS development", "iOS app", "iOS applications"],
    "mongodb": ["MongoDB", "Mongo DB"],
    "microsoft-windows": ["Windows"],
    "aws": ["AWS", "Amazon Web Services"],
    "microsoft-azure": ["Azure"],
    "google-cloud": ["Google Cloud", "GCP"],
    "devops": ["DevOps"],
    "docker": ["Docker"],
    "kubernetes": ["Kubernetes", "K8s"],
    "postgresql": ["PostgreSQL", "Postgres"],
    "javascript": ["JavaScript", "ECMAScript"],
    "typescript": ["TypeScript"],
    "pandas": ["pandas"],
    "cypress": ["Cypress"],
    "playwright": ["Playwright"],
    "postman": ["Postman"],
    "html": ["HTML", "HTML5"],
    "css": ["CSS", "CSS3"],
    "restful-api": ["REST API", "REST APIs", "RESTful API", "RESTful APIs"],
    "machine-learning": ["machine learning"],
    "scikit-learn": ["scikit-learn", "sklearn"],
    "ci-cd": ["CI/CD", "continuous delivery", "continuous integration"],
    "apache-spark": ["Apache Spark", "PySpark"],
    "apache-kafka": ["Apache Kafka", "Kafka"],
    "apache-airflow": ["Apache Airflow", "Airflow"],
    "spring-framework": ["Spring Framework"],
    "robotframework": ["Robot Framework"],
    "behavior-driven-development": ["BDD", "behavior driven development"],
    "test-driven-development": ["TDD", "test driven development", "test-driven development"],
    "cloud-functions": [
        "Google Cloud Functions",
        "GCP Cloud Functions",
        "Firebase Cloud Functions",
        "Cloud Functions for Firebase",
    ],
    "aws-s3": ["Amazon S3", "AWS S3", "S3 buckets"],
    "aws-lambda": ["AWS Lambda"],
    "aws-iam": ["AWS IAM", "Amazon IAM"],
    "aws-rds": ["Amazon RDS", "AWS RDS"],
    "microsoft-sql-server": ["SQL Server"],
    "microsoft-power-bi": ["Power BI"],
    "hibernate-orm": ["Hibernate ORM", "Hibernate"],
    "rag": ["retrieval augmented generation", "retrieval-augmented generation"],
    "large-language-models": ["large language models", "LLMs"],
    "object-oriented-programming": ["OOP", "object-oriented programming"],
    "swift": ["SwiftUI", "Swift programming", "Swift language"],
    "rust": ["Rust programming", "Rust language", "Rust compiler", "Rust code"],
    "helm": ["Helm chart", "Helm charts", "Kubernetes Helm"],
    "k6": ["Grafana k6", "k6"],
    "gcc-machine-description": [],
    "m4": [],
    "dockerfile": ["Dockerfile", "Dockerfiles"],
}
# Additional technical curriculum headings that distinguish courses sharing e.g. Bash.
TOPICS = {
    "shell scripting": r"shell scripts?|shell scripting|bash scripting",
    "command-line workflows": r"command.line|command prompt",
    "process management": r"process management|running processes|process schedul",
    "user and group administration": r"user management|account creation|user and group",
    "file permissions": r"file permissions?|permission bits?|ownership and permissions",
    "error handling": r"exception handling|error handling|exit status|exit codes",
    "test automation": r"test automation|automated tests?|automation testing",
    "test design": r"test cases?|test scenarios?|test design",
    "browser testing": r"browser testing|browser automation|web automation",
    "API testing": r"api test|testing apis|testing rest",
    "regression testing": r"regression test",
    "test doubles and fixtures": r"mocking|test doubles|test fixtures",
    "load testing": r"load test|stress test",
    "socket programming": r"socket programming|network sockets?|socket api",
    "packet analysis": (
        r"packet (?:analysis|capture|sniffing)|analy[sz]e (?:network )?traffic|protocol analysis"
    ),
    "routing and switching": r"routing|network switches|packet switching",
    "serial communication": r"serial communication|uart|usart",
    "peripheral drivers": r"peripheral drivers?|device drivers?|gpio drivers?",
    "interrupt handling": r"interrupt",
    "web accessibility testing": r"accessibility test|testing accessibility|wcag",
    "database administration": r"database administration|database administrator|\bdba\b",
    "database connections": r"database connection|connect(?:ing)? to (?:mysql|postgres|a database)",
    "querying databases": r"sql master|sql essential|mysql database|executing queries",
    "cloud security controls": r"cloud security|protecting data in the cloud|security maturity",
    "secure network operations": r"network security|incident response|security operations",
    "web application development": r"web applications?|web apps?|contact management|contacts app",
    "GUI development": r"graphic(?:al)? user interface|gui applications?|java swing",
    "accessible interfaces": r"screen readers?|keyboard navigation|web accessibility",
    "record creation and updates": r"\bcrud\b",
    "working with services": r"backend api|file server|web api|golang server",
    "quality assurance methods": r"quality assurance|software testing basics",
    "network emulation": r"\bgns3\b|network emulation|network simulations?",
    "the OSI model": r"osi (?:model|layer)|open systems interconnection",
    "switch configuration": r"configure switches|switch configuration|packet tracer|vlan",
    "IP addressing": r"subnet(?:ting|s?)|ip address(?:es|ing)?",
    "conditional logic and loops": r"loops?|control flow|conditionals?|if statements?",
    "variables and data types": r"data types?|datatypes?|variables",
    "language syntax": r"language syntax|powershell syntax|programming syntax",
    "shell commands": r"cmdlets?|shell commands|powershell get command",
    "software build configuration": r"cmake|build system|build scripts|build configuration",
    "container images": r"docker images?|container images?|dockerfiles?",
    "running containers": r"docker containers?|container management|using docker",
    "browser element locators": r"locators?|xpath|selenium grid|webdriver",
    "application state": r"react (?:js )?hooks|usecontext|state management|redux toolkit",
    "data lakehouse layers": r"lakehouse|medallion architecture",
    "compute instances": r"\bec2\b|virtual machine instances",
    "digital memory controllers": r"sdram|dram controller|ddr memory",
    "hardware simulation": r"hardware simulation|digital simulation|fpga simulation",
    "certificate configuration": r"certificate management|configure certificates",
    "REST endpoints": r"rest endpoints?|routing requests|request handling",
    "joins and aggregations": r"aggregate functions|sql joins?|aggregation pipeline",
    "stored procedures": r"stored procedures?|database triggers?",
    "indexes": r"database index|query index|indexing",
    "management dashboards": r"build dashboards?|interactive dashboards?|building dashboards?",
    "versioned builds": r"build automation|software builds|build pipeline",
    "automated provisioning": r"provisioning|provision infrastructure",
    "message queues": r"message queues?|brokered messages|message broker",
    "component rendering": r"rendering|reusable components|component lifecycle",
    "file and directory handling": r"file system|filesystem|working with files|file management",
    "training and evaluation": r"model evaluation|evaluating models|training models",
    "numerical computation": r"numerical computation|numerical methods|vectorized",
    "backups and recovery": r"backup|disaster recovery",
    "microcontroller programming": r"microcontroller|stm32|arduino|arm cortex",
    "register-level programming": r"register.level|hardware registers|peripheral registers",
    "digital logic": r"digital logic|logic design|logic gates",
    "hardware description languages": r"hardware description|systemverilog|vhdl",
    "memory management": r"memory management|virtual memory|memory allocation",
    "data structures": r"data structures?",
    "parallel execution": r"multithreading|concurrency|parallel programming",
    "object-oriented design": r"object.oriented|class inheritance",
    "design patterns": r"design patterns?",
    "dependency injection": r"dependency injection",
    "application deployment": r"application deploy|deploy (?:applications|your application)",
    "release pipelines": r"deployment pipelines?|continuous delivery|continuous integration|ci/cd",
    "workflow automation": r"workflow automation|automate workflows",
    "infrastructure as code": r"infrastructure as code",
    "container orchestration": r"container orchestration|kubernetes clusters?",
    "service monitoring": r"monitoring|observability|telemetry",
    "access control": r"access control|authorization|user permissions",
    "database queries": r"sql queries|database queries|query optimization",
    "relational data modeling": r"relational database|data modeling|data modelling",
    "data ingestion": r"data ingestion|ingest data",
    "batch and stream processing": r"batch processing|stream processing|streaming data",
    "data pipelines": r"data pipelines?|etl pipeline",
    "data visualization": r"data visuali[sz]ation|visuali[sz]e data",
    "machine learning models": r"machine learning models?|train a model|model training",
    "language model applications": r"language models?|llm applications",
    "statistical analysis": r"statistical analysis|hypothesis testing",
    "web services": r"web services?|restful api|rest api",
    "web interfaces": r"user interfaces?|web interfaces?|web components",
    "mobile apps": r"mobile apps?|android apps?|ios apps?",
    "version control": r"version control|git branches|git branching",
}

# Product, protocol and design names are factual subjects, including those without
# a matching SkillBridge taxonomy ID (they can inform the course description).
_CURRICULUM_SUBJECTS = """
Arduino|Raspberry Pi|Java Swing|Tokio|Three Fiber|Dribbble|AMBA|LiteNetLib|z/OS|Sysplex|Elbert|WebGL
PIC18|PIC16|8051|STM32|ESP32|MSP430|AVR|ARM Cortex|MicroBlaze|RISC-V
Vivado|Vitis|Quartus|ModelSim|Proteus|Keil|Microchip|FreeRTOS|Zephyr|Yocto|Buildroot|Zynq
UART|USART|SPI|GPIO|JTAG|Modbus TCP/IP|Modbus|SMBus|NVMe|EEPROM|PCI Express|Ethernet|VLAN
GNS3|OPNsense|pfSense|Packet Tracer|GRE|IPSec|DMVPN|DHCP|BGP|OSPF|Wi-Fi|DNS|SSH|SNMP|IPv6
finite-state machines|Pong|alarm clock|home alarm|digital clock|traffic light|robot car|LCD
electric vehicles|LEDs|DRAM|SDRAM|PWM|ADC|DMA|oscilloscopes|data acquisition
pointers|linked lists|binary trees|sorting algorithms|recursion|arrays|hash tables|inheritance
polymorphism|dynamic programming|generics|streams|lambdas|concurrency|Maven|Mockito|xUnit|NUnit
JUnit|Cucumber|SpecFlow|Katalon|Karate|JMeter|Selenium Grid|WebDriver|XPath|Selenium IDE
Pact|WireMock|Jest|Pytest|Robot Framework|REST Assured|SAST|Selenium WebDriver|Locust|Gatling
HTTP|GraphQL|Swagger|OpenAPI|SOAP|protobuf|webhooks|JWT|OAuth|TLS|CCSP|RAID|SAN|KVM|PXE
PowerShell ISE|Active Directory|Azure DevOps|Ansible Playbooks|EC2|VPC|EKS|RDS|Lambda|S3
ECS|Route 53|CloudFront|CloudWatch|Amazon Bedrock|IAM|API Gateway|CloudFormation|Cloud Run
Elastic Load Balancing|Apache Flink|Apache Airflow|Pandas|NumPy|dbt|Fabric|DAX|Power Query
DirectQuery|Dataproc|BigQuery|Looker|Delta Lake|Unity Catalog|Hive|MapReduce|Flink|RabbitMQ
ElasticSearch|Logstash|Kibana|sliding windows|data lineage|dimensional modeling|OLAP|CDC
PCI DSS|encryption keys|risk management|access policies|disaster recovery|RAID arrays
Moodle|Solidity|Ethereum|Web3|SwiftUI|Redux|Angular Material|WebSockets|Flutter|Jetpack
Room|Spring MVC|Spring Security|WebFlux|Hibernate|Entity Framework|Blazor|ASP.NET MVC
Django REST Framework|SQLAlchemy|Jinja|FastAPI|Mongoose|SCSS|Vite|Formik|Nuxt|Ionic
geospatial data|decision trees|random forests|logistic regression|linear regression
transformers|neural networks|OpenCV|CNNs|recommendation systems|object detection|time series
"""
CURRICULUM_SUBJECTS = [
    name for line in _CURRICULUM_SUBJECTS.strip().splitlines() for name in line.split("|")
]


@cache
def subject_processor():
    processor = KeywordProcessor()
    for name in CURRICULUM_SUBJECTS:
        processor.add_keyword(name, name)
    return processor


def subjects_for(parts, names):
    blocked = {name.casefold() for name in names}
    subjects = []
    for part in parts:
        for name in subject_processor().extract_keywords(part):
            if name.casefold() not in blocked:
                subjects.append(name)
                blocked.add(name.casefold())
                if len(subjects) == 3:
                    return subjects
    return subjects


def clean(text):
    value = text or ""
    for _ in range(3):
        decoded = html.unescape(value)
        if decoded == value:
            break
        value = decoded
    return " ".join(re.sub("<[^>]+>", " ", value).split())


@cache
def keyword_processor():
    processor = KeywordProcessor()
    processor.non_word_boundaries.update({"+", "#"})
    for skill in get_all_skills():
        name = skill.canonical_name
        names = ALIASES.get(skill.id)
        if names is None:
            names = [name] if skill.id not in AMBIGUOUS and len(name) > 2 else []
        for name in names:
            processor.add_keyword(name, skill.id)
    return processor


def skill_ids(text):
    # A comparison or an explicit exclusion is not a skill the lesson teaches.
    text = re.sub(r"\b(?:without|instead of|rather than)\b[^.;!?]*", " ", text, flags=re.I)
    # “Blog Bash” is a blogging workshop name. Keep independent mentions of the shell.
    text = re.sub(r"\bblog bash\b", " ", text, flags=re.I)
    result = set(keyword_processor().extract_keywords(text))
    if re.search(r"(?<![\w+#])C(?:\s*/\s*C\+\+|\s+and\s+assembly)\b", text):
        result.add("c")
    if re.search(r"\bsoftware testing\b", text, re.I) and get_skill_by_id("software-testing"):
        result.add("software-testing")
    if re.search(r"(?:^|[^\w])Java(?![\w])", text, re.I):
        result.add("java")
    if re.search(r"\bSAS\b", text):
        result.add("sas")
    if re.search(r"\bRAG\b", text):
        result.add("rag")
    if re.search(r"\bMCP\b|model context protocol", text, re.I):
        result.add("model-context-protocol")
    if re.search(r"\b(?:AI agents?|agentic AI)\b", text, re.I):
        result.add("agentic-ai")
    if re.search(r"\bAWS\b|Amazon Web Services", text, re.I):
        result.add("aws")
    if re.search(r"\bembedded (?:Linux|C|firmware)\b", text, re.I):
        result.add("embedded-systems")
    if re.search(r"accessibility testing", text, re.I):
        result.add("software-testing")
    if re.search(r"\bAPI testing|automated (?:unit |API |browser )?tests?\b", text, re.I):
        result.add("software-testing")
    if re.search(r"(?<![\w+#])C\s*[,/]\s*C\+\+", text):
        result.add("c")
    if re.search(r"\bGNS3|packet tracer|network emulation|network simulation", text, re.I):
        result.add("computer-networking")
    if re.search(r"\bend[ -]to[ -]end tests?\b", text, re.I):
        result.add("end-to-end-testing")
    return result


def module_focus(sections, title, names):
    """Keep up to two short named curriculum units if standard topics miss the subject."""
    omit = {x.casefold() for x in [title, *names]}
    headings = []
    for section in sections:
        heading = re.sub(
            r"^(?:(?:module|lesson|section|day)\s+)?\d+\s*[.:–\N{EM DASH}-]\s*",
            "",
            section,
            flags=re.I,
        )
        if not 2 <= len(heading.split()) <= 5 or len(heading) > 42 or heading.casefold() in omit:
            continue
        if re.search(
            r"welcome|introduction|overview|getting started|conclusion|prerequisites|"
            r"course|support|bonus|resources|interview|feedback|thank|exercise|quiz|review|"
            r"module \d|section \d|part \d|download|update|certificat|exam|project \d|"
            r"\b(?:your|our|you|we|how|why|what)\b|using the",
            heading,
            re.I,
        ):
            continue
        if not re.fullmatch(r"[\w +./&()#-]+", heading) or not heading.isascii():
            continue
        if heading.casefold() in {h.casefold() for h in headings}:
            continue
        headings.append(heading)
        if len(headings) == 2:
            break
    return headings


def joined(items):
    if len(items) < 2:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def make_record(course):
    title = clean(course["name"])
    url = urlsplit(course.get("url") or "")
    slug = COURSE_PATH.fullmatch(url.path)
    if url.scheme != "https" or url.hostname != "www.udemy.com" or not slug:
        return None
    # Prefer current training when the provider explicitly advertises a vintage syllabus.
    if re.search(
        r"\b20(?:1\d|20|21)\b|selenium [23]\b|qtp 11|angular ?[2-7]\b|"
        r"tableau 10\b|python ?2\.\d|asp\.net core [12]\b|bootstrap [23]\b|php ?5\.\d",
        title,
        re.I,
    ):
        return None
    outcomes = [clean(x) for x in course.get("teaches") or []]
    sections = [clean(x) for x in course.get("syllabus") or []]
    if re.search(
        r"\b(?:practice (?:test|exam)s?|mock (?:test|exam)s?|exam (?:questions|dumps?))\b",
        title,
        re.I,
    ):
        return None
    if EXCLUDE.search(" ".join([title, clean(course.get("description")), *outcomes, *sections])):
        return None
    if sections and all(
        re.fullmatch(r"(?:practice|mock) (?:tests?|exams?)", name, re.I) for name in sections
    ):
        return None
    if re.search(
        r"make money|passive income|dropshipping|affiliate marketing|day trading|personal brand|"
        r"dialectical behavio|for project managers|resume mastery|career coach|for executives",
        title,
        re.I,
    ):
        return None
    if not outcomes and not sections:
        return None
    subtitle = clean(course.get("description"))
    if re.search(r"(?:prerequisite|prior knowledge|already familiar)", subtitle, re.I):
        subtitle = ""
    scores = Counter()
    for text, weight in [
        (title, 7),
        (subtitle, 4),
        *((s, 3) for s in outcomes),
        *((s, 1) for s in sections),
    ]:
        scores.update({skill: weight for skill in skill_ids(text)})
    # Require teaching evidence in the title, educational subtitle, objectives or module headings.
    supported = set().union(*(skill_ids(s) for s in [title, subtitle, *outcomes, *sections]))
    tags = [s for s in sorted(supported, key=lambda s: (-scores[s], s)) if scores[s] >= 3][:10]
    if "webpack" in tags and re.search(
        r"Xilinx|FPGA", " ".join([title, subtitle, *outcomes]), re.I
    ):
        tags.remove("webpack")  # Xilinx ISE WebPACK is unrelated to the JavaScript bundler
    if not tags:
        return None
    names = [get_skill_by_id(s).canonical_name for s in tags]
    curriculum = " ".join([title, subtitle, *outcomes, *sections])
    topic_scores = [
        (label, len(re.findall(pattern, curriculum, re.I))) for label, pattern in TOPICS.items()
    ]
    topics = [
        label
        for label, score in sorted(topic_scores, key=lambda item: -item[1])
        if score and label.casefold() not in {n.casefold() for n in names}
    ][:4]
    summary = "The curriculum covers " + joined(names[:5]) + "."
    if topics:
        summary += " Topics include " + joined(topics) + "."
    subjects = subjects_for([title, subtitle, *outcomes, *sections], [*names, *topics])
    if subjects:
        summary += " Specific subjects include " + joined(subjects) + "."
    if not subjects and len(summary) < 130:
        headings = module_focus(sections, title, names)
        if headings:
            summary += " Curriculum units include " + joined(headings) + "."
    # A list of one or two generic skills is too thin to distinguish this course in search.
    if not topics and not subjects and len(summary) < 56:
        return None
    canonical = f"https://www.udemy.com/course/{slug[1]}/"
    result = dict(
        platform="udemy",
        external_id=slug[1],
        title=title,
        url=canonical,
        description=summary,
        skill_tags=tags,
        source_url=canonical,
        verified_at=course["verified_at"],
    )
    access = str(course.get("isAccessibleForFree")).lower()
    if access in {"true", "false"}:
        result.update(
            access_type="free" if access == "true" else "paid", access_source_url=canonical
        )
    level = LEVELS.get(course.get("educationalLevel"))
    if level:
        result["level"] = level
    duration = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", course.get("duration") or "")
    if duration:
        hours, minutes, seconds = [int(x or 0) for x in duration.groups()]
        total = round(hours + minutes / 60 + seconds / 3600, 2)
        if total > 0:
            result["duration_hours"] = total
    return result


def read_course(url):
    """Read only through the public structured course metadata, with a fixed transfer cap."""
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname != "www.udemy.com"
        or not COURSE_PATH.fullmatch(parsed.path)
    ):
        raise ValueError("Expected a public Udemy course URL")
    with urlopen(url, timeout=20) as response:
        final_url = urlsplit(response.url)
        if final_url.hostname != parsed.hostname or not COURSE_PATH.fullmatch(final_url.path):
            return None
        page = bytearray()
        while len(page) < 400_000:
            chunk = response.read(32_768)
            if not chunk:
                break
            page.extend(chunk)
            for block in JSON_LD.findall(page):
                data = json.loads(block)
                candidates = data if isinstance(data, list) else data.get("@graph", [data])
                for item in candidates:
                    if not isinstance(item, dict) or item.get("@type") != "Course":
                        continue
                    if not str(item.get("inLanguage", "")).lower().startswith("en"):
                        return None
                    instance = item.get("hasCourseInstance") or {}
                    return make_record(
                        {
                            **item,
                            "duration": instance.get("courseWorkload")
                            if isinstance(instance, dict)
                            else None,
                            "syllabus": [
                                s["name"]
                                for s in item.get("syllabusSections", [])
                                if isinstance(s, dict) and s.get("name")
                            ],
                            "verified_at": datetime.now(UTC).date().isoformat(),
                        }
                    )
    return None


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("urls", type=Path)
    args.add_argument("--output", type=Path, required=True)
    options = args.parse_args()
    if options.output.exists():
        args.error("Use a new output path so a partial refresh cannot replace a verified manifest")
    rows = {}
    counts = Counter()
    for url in sorted(set(options.urls.read_text().splitlines())):
        if not url.strip():
            continue
        try:
            record = read_course(url.strip())
        except HTTPError as exc:
            if exc.code == 429:
                raise SystemExit("Provider rate limit reached. Stop and try again later.") from exc
            counts[f"http_{exc.code}"] += 1
        except (TimeoutError, URLError, ValueError) as exc:
            counts[type(exc).__name__] += 1
        else:
            if record:
                rows[record["url"]] = record
            else:
                counts["unavailable_or_ineligible"] += 1
        time.sleep(0.5)
    if not rows:
        raise SystemExit("No verified courses")
    options.output.write_text(
        json.dumps([rows[k] for k in sorted(rows)], indent=2, ensure_ascii=False) + "\n"
    )
    print(json.dumps({"verified": len(rows), "excluded": counts}))


if __name__ == "__main__":
    main()
