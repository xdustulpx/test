from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def clean_text(s: str | None) -> str:
    """Strip markup (Crossref titles carry <i>, <sub>, JATS tags), unescape entities, collapse whitespace."""
    if not s:
        return ""
    s = _TAG.sub(" ", s)
    s = html.unescape(s)
    s = _WS.sub(" ", s).strip()
    # "8.17- μ W" -> "8.17-μW": remove the spaces that tag stripping leaves around inline symbols
    s = re.sub(r"(?<=[-–(])\s+|\s+(?=[)])", "", s)
    s = re.sub(r"(?<=μ)\s+(?=[A-Za-z])", "", s)
    return s


@dataclass
class Paper:
    uid: str            # "arxiv:2411.01234" or "doi:10.1109/jssc.2026.123"
    source: str         # "arxiv" | "crossref"
    title: str
    abstract: str = ""
    authors: list = field(default_factory=list)
    venue: str = ""
    published: str = ""  # YYYY-MM-DD (or YYYY-MM)
    url: str = ""
    pdf_url: str = ""
