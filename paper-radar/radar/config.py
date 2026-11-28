from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Topic:
    id: str
    name: str
    keywords: list  # core [phrase, weight]: any one of these puts a paper in the topic
    supporting: list = field(default_factory=list)  # only count when a core keyword also matched
    needs_context: bool = False  # topic counts only if a context keyword (CMOS, converter...) matched too


@dataclass
class Config:
    root: Path
    db_path: Path
    digest_dir: Path
    lookback_days: int
    min_score: float
    sources: dict
    topics: list = field(default_factory=list)
    context_keywords: list = field(default_factory=list)
    negative_keywords: list = field(default_factory=list)
    arxiv_query_terms: list = field(default_factory=list)

    def topic(self, topic_id: str) -> Topic | None:
        return next((t for t in self.topics if t.id == topic_id), None)


def load_config(path: Path | str | None = None) -> Config:
    path = Path(path) if path else ROOT / "config.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    root = path.resolve().parent

    def resolve(p: str) -> Path:
        p = Path(p).expanduser()
        return p if p.is_absolute() else root / p

    return Config(
        root=root,
        db_path=resolve(raw.get("db_path", "data/radar.sqlite3")),
        digest_dir=resolve(raw.get("digest_dir", "digests")),
        lookback_days=int(raw.get("lookback_days", 7)),
        min_score=float(raw.get("min_score", 4)),
        sources=raw.get("sources", {}),
        topics=[Topic(t["id"], t["name"], t["keywords"], t.get("supporting", []), bool(t.get("needs_context")))
                for t in raw.get("topics", [])],
        context_keywords=raw.get("context_keywords", []),
        negative_keywords=raw.get("negative_keywords", []),
        arxiv_query_terms=raw.get("arxiv_query_terms", []),
    )
