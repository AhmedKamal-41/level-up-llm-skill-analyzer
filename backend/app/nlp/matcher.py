"""Skill extraction - the single place text becomes a set of skill ids.

Both pipelines (resume/JD analysis and the jobs cron) call extract_skill_ids, so
extraction is symmetric: the same text always yields the same ids no matter which
pipeline asks. Matching is rule-based via FlashText against the taxonomy's surface
map - no fuzzy matching, no LLM, fully deterministic.

Two FlashText processors are built once at import and shared read-only:

  - the main CASE-INSENSITIVE matcher, loaded with every taxonomy surface except a
    few short forms that are precision poison in lowercase (see EXCLUDED_SURFACES);
  - a small CASE-SENSITIVE matcher (see CASE_SENSITIVE_SURFACES) that rescues those
    short forms by requiring the exact capitalization people actually write.

extract_skill_ids runs both and unions the result.
"""

import logging
import re
import time

from flashtext import KeywordProcessor

from app.nlp.taxonomy import CONTEXT_ONLY_SKILL_IDS, get_surface_to_id_map
from app.nlp.text_clean import normalize

logger = logging.getLogger(__name__)

# A requisition number such as "Req R-105519" is unrelated to R programming.
# AWS: S3, Lambda, EC2 is a common cloud-services list. Do not promote generic
# lambda expressions merely because AWS is mentioned elsewhere in the paragraph.
_AWS_LAMBDA_LIST = re.compile(
    r"\b(?:aws|amazon web services)(?:\s+services)?\s*[(:\u2014-]\s*"
    r"(?:(?:s3|ec2|sqs|sns|iam|dynamodb|cloudwatch|api gateway)\s*[,/]\s*)*"
    r"lambda(?=\s*[,/).;]|\s*$)",
    re.I,
)
# FlashText treats a hyphen as a boundary. Even without bad aliases, the
# leading "JAX" in JAX-RS or JAX-WS would match the numerical library.
_JAVA_XML_API = re.compile(r"\bjax[-\s](?:rs|ws|rpc)\b", re.I)
_REQUISITION = re.compile(r"\b(?:req(?:uisition)?(?:\s+id)?[\s:#-]*)?R-\d{3,}\b", re.I)

# Only these exact surfaces need disambiguation. FlashText still accepts a longer
# qualified spelling (for instance "Android Espresso") as a complete match.
_DOMAIN_CUES = {
    name: re.compile(r"\b(?:" + terms + r")\b", re.I)
    for name, terms in {
        "packer": r"amis?|machine images?|images?|terraform|ansible|hcl|provisioners?|hashicorp",
        "curl": r"https?|apis?|endpoints?|requests?|urls?|shell|bash|postman|wget|command.line",
        "cosign": r"sigstore|oci|containers?|attestations?|signatures?|images?|signing|registry",
        "celery": r"python|django|rabbitmq|redis|queues?|workers?|tasks?|asynchronous|brokers?",
        "cucumber": r"gherkin|bdd|test(?:s|ing)?|test automation|feature files?|step definitions?",
        "oban": r"elixir|phoenix|ecto|background jobs?|job (?:queues?|processing|scheduling)",
        "rest assured": r"api|http|java|junit|testing framework|test automation",
        "core data": r"apple|ios|swift|macos|xcode|persistence|nsmanagedobject(?:context)?",
        "accessibility insights": r"microsoft|browser extension|automated checks|fastpass|axe",
        "great expectations": r"data (?:quality|validation)|dataframes?|expectation suites?|"
        r"(?:validate|validated|validating) (?:data|schemas?)|dbt|pandas|spark|etl",
        "espresso": r"android|kotlin|instrumentation|instrumented tests?|ui tests?|uiautomator",
        "voiceover": r"apple|ios|macos|screen readers?|accessibility|accessible|wcag|nvda|jaws",
        "shiny": r"(?-i:R)|posit|rstudio|dashboards?|reactive|interactive apps?",
        "lighthouse": r"chrome|web vitals|web performance|performance audits?|"
        r"accessibility audits?|pagespeed",
        "retrofit": r"android|kotlin|http|api client|okhttp|gson|square",
    }.items()
}
# Reject an ordinary phrase only when it includes the occurrence under review.
# This still gives credit when the same sentence uses the tool in another clause.
_ORDINARY_PHRASES = {
    name: re.compile(r"\b(?:" + terms + r")\b", re.I)
    for name, terms in {
        "parquet": r"parquet(?: wood)? (?:floor(?:s|ing)?|tiles?|boards?|patterns?)|"
        r"(?:hardwood|oak|herringbone|walnut|laid|sanded|refinished) (?:the )?parquet",
        "packer": r"(?:warehouse|order|meat|picker|produce|package)[ /-]+packer|"
        r"packer (?:at|in) (?:a |the )?warehouse",
        "curl": r"(?:bicep[s]?|barbell|dumbbell|leg|hamstring|hair)[ -]curl|"
        r"curl (?:the |your |my |her |their )?(?:hair|eyelashes|weights)|curl pattern",
        "cosign": r"cosign (?:\w+ ){0,3}(?:loan|lease|mortgage|agreement|debt|application)s?",
        "celery": r"(?:diced|chopped|fresh|raw|braised) celery|celery (?:stalks?|seeds?|soup|salt)",
        "oban": r"oban,? (?:scotland|argyll)|(?:town|port) of oban",
        "rest assured": r"rest assured that|(?:can|may|please) rest assured",
        "great expectations": r"dickens(?:'s|')? (?:novel )?great expectations|"
        r"great expectations by (?:charles )?dickens|(?:had|have) great expectations for",
        "core data": r"core data (?:assets?|points?|sources?|fields?|sets?|values?)",
        "accessibility insights": r"(?:share[d]?|gathered|gleaned) (?:their |our )?"
        r"accessibility insights (?:with|from)",
        "espresso": r"espresso (?:machines?|shots?|beans?|drinks?)|(?:brewed|iced) espresso",
        "voiceover": r"voiceover (?:artist|actor|narration|recording)s?|recorded (?:a )?voiceover",
        "shiny": r"shiny (?:new|metal|surface|objects?|finish|silver)",
        "lighthouse": r"lighthouse (?:keeper|tower|beacon)s?|(?:coastal|historic) lighthouse",
        "retrofit": r"retrofit (?:\w+ ){0,2}(?:buildings?|fixtures?|vehicles?|homes?|lighting)",
    }.items()
}
_GUARDED_SURFACES = _DOMAIN_CUES.keys() | _ORDINARY_PHRASES.keys()
_DISTINCTIVE_CASE = {"REST Assured", "Core Data", "Accessibility Insights"}
_NAMED_SQL_TECHNIQUES = {"sql-joins", "sql-window-functions"}
# Great Expectations is also a book title. Require an explicit software action,
# technical purpose, or product noun to resolve a title-cased name on its own.
_GX_SETUP = re.compile(
    r"\b(?:install(?:ed)?|configur(?:e|ed)|integrat(?:e|ed)|deploy(?:ed)?) $", re.I
)
_GX_USE = re.compile(r"\b(?:use[sd]?|using|run|ran|running|appl(?:y|ied)) $", re.I)
_GX_PURPOSE = re.compile(
    r"^ to (?:assert|audit|automate|block|catch|check|compare|detect|enforce|fail|flag|"
    r"gate|inspect|monitor|profile|quarantine|reject|scan|screen|test|track|validate|verify|"
    r"(?:\w+ ){1,6}(?:checks?|assertions?|schemas?|datasets?|pipelines?|validators?))\b",
    re.I,
)
_GX_PRODUCT = re.compile(r"^ (?:data checks?|validators?|checkpoints?|library|framework)\b", re.I)
_GX_LITERATURE = re.compile(r"\b(?:novel|book|literary|literature|fiction(?:al)?|dickens)\b", re.I)
_CLAUSE_BOUNDARY = re.compile(r"[\n;!?•|]|\.(?=\s|$)")
_TECH_LIST_HEADING = re.compile(r"\b(?:technical skills|tech stack|technologies|tools)\s*:", re.I)
_LIST_SEPARATOR = re.compile(r" *(?:[,/|]|,? and) *", re.I)
_COMMAND_ARGUMENT = {
    "curl": re.compile(r"\s+(?:-{1,2}[a-z0-9]|['\"]?https?://)", re.I),
    "cosign": re.compile(
        r"\s+(?:-{1,2}\w|(?:sign|verify|attest|generate-key-pair|download)\b)", re.I
    ),
    "packer": re.compile(r"\s+(?:-{1,2}\w|(?:build|validate|init|fmt|inspect|plugins)\b)", re.I),
}


# INCLUSION PRINCIPLE for the case-sensitive set: a surface belongs here iff it is
# a genuine skill surface that is (a) <=4 chars or a known uppercase acronym, AND
# (b) whose lowercase form is a common English word / single letter that caused or
# would cause false positives in case-insensitive matching. The key listed is the
# EXACT capitalization people write for the skill; the value is its skill id.
#
# Applying (a)+(b) to the candidates:
#   R  -> single letter, "r" is a stray-letter/subreddit fragment (FP)         [in]
#   Go -> "go" is an ubiquitous English verb ("go live", "go-to")              [in]
#   C  -> single letter, "c" matches any stray "c"                             [in]
#   AD -> "ad" = advertisement, a common word (FP'd on resume prose)           [in]
# Excluded after testing against (b):
#   D   -> no "D" language entry exists in the taxonomy (nothing to rescue).
#   TF  -> unrescuable: uppercase "TF" overwhelmingly means term-frequency
#          ("TF-IDF"), not TensorFlow, so case-sensitivity does not help. The
#          "tf" alias is dropped in build_taxonomy.py instead.
#   SAS / SSE -> their lowercase forms are NOT common English words and (FlashText
#          being word-boundary aware) never collide inside other tokens, so they
#          cause no FPs - they stay case-insensitive (strictly higher recall).
# Deliberately NOT rescued anywhere (ambiguous even uppercase):
#   AI  -> "AI" = artificial intelligence AND Adobe Illustrator; unrescuable.
#          Illustrator stays reachable via "Illustrator" only.
#   EDA -> ambiguous uppercase (exploratory data analysis vs event-driven arch).
#          event-driven-architecture must match via its full phrase.
#   ROC -> the ML metric, not the Roc language; "roc"/"ROC" dropped as a surface.
CASE_SENSITIVE_SURFACES = {
    "R": "r",
    "Go": "go",
    "C": "c",
    "AD": "microsoft-active-directory",
}

# Surfaces removed from the CASE-INSENSITIVE matcher. The lowercase forms of every
# case-sensitive surface go here (so e.g. lowercase "go" no longer fires), plus two
# entries reachable only via their compound aliases because the bare word is prose
# poison in either case: "less" (Less CSS -> "less css"/"lesscss") and "roc" (the
# Roc language -> "roc lang"; bare "roc"/"ROC" means the ROC/AUC metric).
EXCLUDED_SURFACES = {surface.lower() for surface in CASE_SENSITIVE_SURFACES} | {"less", "roc"}


def build_keyword_processor() -> KeywordProcessor:
    """Load taxonomy surfaces into a case-insensitive FlashText trie.

    add_keyword(surface_form, skill_id) makes a match return the canonical id
    rather than the matched text, so extraction is normalized for free. FlashText
    handles longest-match and word boundaries itself, including names with . / + #
    such as Node.js, C++, and C#. Surfaces in EXCLUDED_SURFACES are skipped - they
    are matched case-sensitively (or not at all) instead.
    """
    keyword_processor = KeywordProcessor(case_sensitive=False)
    for surface_form, skill_id in get_surface_to_id_map().items():
        if surface_form in EXCLUDED_SURFACES:
            continue
        keyword_processor.add_keyword(surface_form, skill_id)
    return keyword_processor


def build_case_sensitive_processor() -> KeywordProcessor:
    """Load the curated CASE_SENSITIVE_SURFACES into a case-sensitive FlashText trie.

    "#", "+", and "&" are registered as non-word-boundaries so a one-letter surface
    sitting next to one is treated as part of a larger token, not a match: "C#" and
    "C++" must NOT yield C, and "R&D" must NOT yield R. ("-" and "." are left as
    boundaries so "Go-based" and a sentence-final "Go." still match.)
    """
    keyword_processor = KeywordProcessor(case_sensitive=True)
    for boundary_char in "#+&":
        keyword_processor.add_non_word_boundary(boundary_char)
    for surface_form, skill_id in CASE_SENSITIVE_SURFACES.items():
        keyword_processor.add_keyword(surface_form, skill_id)
    return keyword_processor


_build_start = time.perf_counter()
_keyword_processor = build_keyword_processor()
_ci_build_ms = (time.perf_counter() - _build_start) * 1000

_build_start = time.perf_counter()
_case_sensitive_processor = build_case_sensitive_processor()
_cs_build_ms = (time.perf_counter() - _build_start) * 1000

KEYWORD_COUNT = len(get_surface_to_id_map())
BUILD_MS = _ci_build_ms + _cs_build_ms

logger.info(
    "matcher ready: %d case-insensitive keywords in %.1f ms + %d case-sensitive in %.1f ms",
    KEYWORD_COUNT,
    _ci_build_ms,
    len(CASE_SENSITIVE_SURFACES),
    _cs_build_ms,
)


def _is_js_file_suffix(cleaned: str, start: int, end: int) -> bool:
    """True when this match is the ".js" tail of a framework name, not the JS skill.

    FlashText treats "." as a word boundary, so the bare "js" alias matches the
    ".js" suffix of an unmapped framework ("D3.js" -> a spurious javascript hit).
    A standalone "JS" ("HTML / CSS / JS") is preceded by whitespace, not a dot, so
    only the dot-preceded case is rejected.
    """
    return cleaned[start:end].lower() == "js" and start > 0 and cleaned[start - 1] == "."


def _has_tool_context(
    text: str, matches: list[tuple[str, int, int]], index: int, surface: str
) -> bool:
    """Check the nearby clause and immediate neighbors of a bare, ambiguous name."""
    _, start, end = matches[index]
    before = _CLAUSE_BOUNDARY.split(text[max(0, start - 80) : start])[-1]
    after = _CLAUSE_BOUNDARY.split(text[end : end + 80], maxsplit=1)[0]
    spelling = text[start:end]
    clause = before + spelling + after
    ordinary = _ORDINARY_PHRASES.get(surface)
    if ordinary and any(
        m.start() <= len(before) and m.end() >= len(before) + len(spelling)
        for m in ordinary.finditer(clause)
    ):
        return False
    if surface == "parquet" or spelling in _DISTINCTIVE_CASE:
        return True
    if spelling == "Great Expectations" and not _GX_LITERATURE.search(clause):
        if _GX_SETUP.search(before) or _GX_PRODUCT.match(after):
            return True
        if _GX_USE.search(before) and _GX_PURPOSE.match(after):
            return True
    command = _COMMAND_ARGUMENT.get(surface)
    if command and command.match(after):
        return True
    if _DOMAIN_CUES[surface].search(clause) or _TECH_LIST_HEADING.search(before):
        return True
    # A neighboring known technology can establish a list. Two ambiguous
    # words alone cannot establish one ("cucumber and celery").
    for adjacent in (index - 1, index + 1):
        if 0 <= adjacent < len(matches):
            _, left, right = matches[adjacent]
            separator = text[right:start] if adjacent < index else text[end:left]
            if text[left:right].lower() not in _GUARDED_SURFACES and _LIST_SEPARATOR.fullmatch(
                separator
            ):
                return True
    return False


def extract_skill_ids(text: str) -> set[str]:
    """Return the set of canonical skill ids found in the text.

    The input is normalized first so unicode noise does not cause misses. Both the
    case-insensitive and case-sensitive matchers run over the same cleaned text and
    their ids are unioned. The result is always canonical ids - never surface forms
    or aliases - and is deduped because it is a set.
    """
    # Keep line boundaries for context checks while retaining the ordinary
    # whitespace folding (including cross-line multiword matches) in FlashText.
    lines = "\n".join(filter(None, map(normalize, text.splitlines())))
    lines = _JAVA_XML_API.sub(" ", _REQUISITION.sub(" ", lines))
    cleaned = lines.replace("\n", " ")
    matches = _keyword_processor.extract_keywords(cleaned, span_info=True)
    ids: set[str] = set()
    for i, (skill_id, start, end) in enumerate(matches):
        if _is_js_file_suffix(cleaned, start, end):
            continue
        surface = cleaned[start:end].lower()
        if surface in _GUARDED_SURFACES and not _has_tool_context(lines, matches, i, surface):
            continue
        ids.add(skill_id)
        # A longest-match technique span may contain its own explicit language
        # mention. Aliases such as "left join" do not name the language.
        if skill_id in _NAMED_SQL_TECHNIQUES and "sql" in surface.split():
            ids.add("sql")
    # The case-sensitive pass also knows bare "AD". Mask this specific compound
    # only once the loaded taxonomy has actually identified its Entra ID owner.
    case_sensitive_text = (
        re.sub(r"\bazure ad\b", " ", cleaned, flags=re.I)
        if "microsoft-entra-id" in ids
        else cleaned
    )
    ids.update(_case_sensitive_processor.extract_keywords(case_sensitive_text))
    if _AWS_LAMBDA_LIST.search(cleaned):
        ids.add("aws-lambda")
    return ids


def extract_assessable_skill_ids(text: str) -> set[str]:
    """Select résumé and job skills that can count toward a match or a gap."""
    return extract_skill_ids(text) - CONTEXT_ONLY_SKILL_IDS
