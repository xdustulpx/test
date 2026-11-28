from __future__ import annotations

import json

from . import db
from .scoring import Scorer
from .sources import fetch_all


def ingest(con, cfg, papers: list, today: str | None = None) -> int:
    """Score and store papers. Returns how many were new to the database."""
    scorer = Scorer(cfg)
    new = 0
    seen = set()
    for p in papers:
        if p.uid in seen:
            continue
        seen.add(p.uid)
        new += db.upsert(con, p, scorer.score(p.title, p.abstract), today=today)
    con.commit()
    return new


def rescore(con, cfg) -> int:
    """Re-apply the scoring rules from config.json to every stored paper."""
    scorer = Scorer(cfg)
    rows = con.execute("SELECT uid, title, abstract FROM papers").fetchall()
    for r in rows:
        res = scorer.score(r["title"], r["abstract"])
        con.execute("UPDATE papers SET score=?, best_topic=?, topic_scores=?, matched=? WHERE uid=?",
                    (res.total, res.best_topic, json.dumps(res.topics),
                     json.dumps(res.matched, ensure_ascii=False), r["uid"]))
    con.commit()
    return len(rows)


def fetch_and_store(con, cfg, days=None, only=None, log=print) -> dict:
    papers, errors = fetch_all(cfg, days=days, only=only, log=log)
    new = ingest(con, cfg, papers)
    relevant = con.execute(
        "SELECT COUNT(*) FROM papers WHERE first_seen = date('now','localtime') AND score >= ?",
        (cfg.min_score,)).fetchone()[0]
    db.log_run(con, len(papers), new, errors)
    return {"fetched": len(papers), "new": new, "relevant_today": relevant, "errors": errors}
