"""Keyword relevance scoring. Title hits count double; all-caps acronyms match case-sensitively."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

TITLE_WEIGHT = 2.0


def _normalize(s: str) -> str:
    return re.sub(r"[‐-―−]", "-", s or "")  # unify unicode dashes (DC–DC -> DC-DC)


def compile_phrase(phrase: str) -> re.Pattern:
    """'low-dropout' also matches 'low dropout' / 'lowdropout'; trailing plural 's' allowed."""
    words = re.split(r"[-\s]+", phrase.strip())
    body = r"[-\s]?".join(re.escape(w) for w in words)
    if words[-1][-1:].isalpha():
        body += r"s?"
    is_acronym = phrase.replace("-", "").isupper()
    flags = 0 if is_acronym else re.IGNORECASE
    # a digit may precede (so "65nm" matches "nm"), a letter may not
    return re.compile(rf"(?<![A-Za-z]){body}(?![A-Za-z0-9])", flags)


@dataclass
class ScoreResult:
    total: float = 0.0
    topics: dict = field(default_factory=dict)   # topic_id -> score
    matched: dict = field(default_factory=dict)  # topic_id -> [phrases]
    best_topic: str | None = None


class Scorer:
    def __init__(self, cfg):
        comp = lambda kws: [(p, float(w), compile_phrase(p)) for p, w in kws]
        self.topics = [(t.id, comp(t.keywords), comp(t.supporting), t.needs_context) for t in cfg.topics]
        self.context = [(p, float(w), compile_phrase(p)) for p, w in cfg.context_keywords]
        self.negative = [(p, float(w), compile_phrase(p)) for p, w in cfg.negative_keywords]

    @staticmethod
    def _hit(rx, title, abstract) -> float:
        if rx.search(title):
            return TITLE_WEIGHT
        if rx.search(abstract):
            return 1.0
        return 0.0

    def score(self, title: str, abstract: str = "") -> ScoreResult:
        title, abstract = _normalize(title), _normalize(abstract)
        res = ScoreResult()
        bonus = sum(w * self._hit(rx, title, abstract) for _, w, rx in self.context)
        for tid, core, supporting, needs_context in self.topics:
            if needs_context and bonus <= 0:
                continue  # e.g. a piezoelectric damper is "energy harvesting" but not circuits
            s, hits = 0.0, []
            for phrase, w, rx in core:
                m = self._hit(rx, title, abstract)
                if m:
                    s += w * m
                    hits.append(phrase)
            if s <= 0:
                continue  # "capacitor-less" alone (an LNA, a rectifier) says nothing about LDOs
            for phrase, w, rx in supporting:
                m = self._hit(rx, title, abstract)
                if m:
                    s += w * m
                    hits.append(phrase)
            if s > 0:
                res.topics[tid] = s
                res.matched[tid] = hits
        if not res.topics:
            return res
        penalty = sum(w * self._hit(rx, title, abstract) for _, w, rx in self.negative)
        res.best_topic = max(res.topics, key=res.topics.get)
        res.total = round(sum(res.topics.values()) + bonus + penalty, 2)
        return res
