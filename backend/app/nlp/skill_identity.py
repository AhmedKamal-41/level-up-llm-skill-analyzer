"""Report-local skill identities for source-verified names outside the catalog."""

import re

PREFIX = "evidence:"


def is_evidence_skill(skill_id: str) -> bool:
    return skill_id.startswith(PREFIX)


def evidence_name(skill_id: str) -> str:
    return skill_id.removeprefix(PREFIX)


def literal_skill_match(text: str, label: str) -> re.Match[str] | None:
    # Separators inside one product name must not credit a shorter, unrelated skill:
    # C inside C++, core inside axe-core, or SQL inside a module path.
    return re.search(
        r"(?<![\w+#/.-])" + re.escape(label) + r"(?![\w+#/-]|\.\w)", text, re.IGNORECASE
    )
