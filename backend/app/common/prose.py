"""Display punctuation for plain report text, including older saved results."""

import re
from typing import Annotated

from pydantic import AfterValidator

_PROSE = re.compile(
    r"\b(?:https?://|mailto:)[^\s<>\"\x60]+|(?P<dash>\u2014|&(?:mdash|#0*8212|#x0*2014);)",
    re.IGNORECASE,
)


def display_prose(text: str) -> str:
    """Keep linked addresses exact when normalizing the surrounding prose."""
    return _PROSE.sub(lambda match: "-" if match.lastgroup == "dash" else match[0], text)


ReportProse = Annotated[str, AfterValidator(display_prose)]
