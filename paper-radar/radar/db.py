"""SQLite storage. Re-fetching a paper updates its metadata but never touches your read/star state."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    uid          TEXT PRIMARY KEY,
    source       TEXT NOT NULL,
    title        TEXT NOT NULL,
    abstract     TEXT NOT NULL DEFAULT '',
    authors      TEXT NOT NULL DEFAULT '[]',
    venue        TEXT NOT NULL DEFAULT '',
    published    TEXT NOT NULL DEFAULT '',
    url          TEXT NOT NULL DEFAULT '',
    pdf_url      TEXT NOT NULL DEFAULT '',
    first_seen   TEXT NOT NULL,
    score        REAL NOT NULL DEFAULT 0,
    best_topic   TEXT,
    topic_scores TEXT NOT NULL DEFAULT '{}',
    matched      TEXT NOT NULL DEFAULT '{}',
    state        TEXT NOT NULL DEFAULT 'new' CHECK (state IN ('new','want','read')),
    starred      INTEGER NOT NULL DEFAULT 0,
    state_changed TEXT
);
CREATE INDEX IF NOT EXISTS idx_papers_seen  ON papers(first_seen);
CREATE INDEX IF NOT EXISTS idx_papers_score ON papers(score);
CREATE TABLE IF NOT EXISTS runs (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    started   TEXT NOT NULL,
    fetched   INTEGER NOT NULL,
    inserted  INTEGER NOT NULL,
    errors    TEXT NOT NULL DEFAULT '[]'
);
"""

STATES = ("new", "want", "read")


def connect(path: Path) -> sqlite3.Connection:
    path = Path(path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), check_same_thread=False)
    con.row_factory = sqlite3.Row
    if str(path) != ":memory:":
        con.execute("PRAGMA journal_mode=WAL")  # lets the web server read while a fetch writes
    con.executescript(SCHEMA)
    return con


def upsert(con, paper, result, today: str | None = None) -> bool:
    """Insert or refresh a paper. Returns True if it is new to the database."""
    today = today or dt.date.today().isoformat()
    exists = con.execute("SELECT 1 FROM papers WHERE uid=?", (paper.uid,)).fetchone() is not None
    con.execute(
        """INSERT INTO papers (uid, source, title, abstract, authors, venue, published, url, pdf_url,
                               first_seen, score, best_topic, topic_scores, matched)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(uid) DO UPDATE SET
               title=excluded.title, abstract=excluded.abstract, authors=excluded.authors,
               venue=excluded.venue, published=excluded.published, url=excluded.url,
               pdf_url=excluded.pdf_url, score=excluded.score, best_topic=excluded.best_topic,
               topic_scores=excluded.topic_scores, matched=excluded.matched""",
        (paper.uid, paper.source, paper.title, paper.abstract, json.dumps(paper.authors, ensure_ascii=False),
         paper.venue, paper.published, paper.url, paper.pdf_url, today, result.total, result.best_topic,
         json.dumps(result.topics), json.dumps(result.matched, ensure_ascii=False)),
    )
    return not exists


def set_state(con, uid: str, state: str) -> bool:
    if state not in STATES:
        raise ValueError(f"state must be one of {STATES}")
    cur = con.execute("UPDATE papers SET state=?, state_changed=? WHERE uid=?",
                      (state, dt.datetime.now().isoformat(timespec="seconds"), uid))
    con.commit()
    return cur.rowcount > 0


def set_starred(con, uid: str, starred: bool) -> bool:
    cur = con.execute("UPDATE papers SET starred=? WHERE uid=?", (1 if starred else 0, uid))
    con.commit()
    return cur.rowcount > 0


def row_to_dict(r) -> dict:
    d = dict(r)
    for k in ("authors", "topic_scores", "matched"):
        d[k] = json.loads(d[k])
    d["starred"] = bool(d["starred"])
    return d


def query(con, *, topic=None, state=None, q=None, min_score=0.0, starred=None,
          sort="score", limit=50, offset=0) -> tuple:
    where, args = ["score >= ?"], [float(min_score)]
    if topic:
        where.append("json_extract(topic_scores, '$.' || ?) IS NOT NULL")
        args.append(topic)
    if state in STATES:
        where.append("state = ?")
        args.append(state)
    if starred:
        where.append("starred = 1")
    if q:
        where.append("(title LIKE ? OR abstract LIKE ? OR authors LIKE ?)")
        args += [f"%{q}%"] * 3
    order = {"score": "score DESC, published DESC", "date": "published DESC, score DESC",
             "seen": "first_seen DESC, score DESC"}.get(sort, "score DESC")
    w = " AND ".join(where)
    total = con.execute(f"SELECT COUNT(*) FROM papers WHERE {w}", args).fetchone()[0]
    rows = con.execute(f"SELECT * FROM papers WHERE {w} ORDER BY {order} LIMIT ? OFFSET ?",
                       args + [int(limit), int(offset)]).fetchall()
    return total, [row_to_dict(r) for r in rows]


def topic_counts(con, min_score: float) -> dict:
    out = {}
    for r in con.execute("SELECT topic_scores, state FROM papers WHERE score >= ?", (min_score,)):
        for t in json.loads(r["topic_scores"]):
            c = out.setdefault(t, {"total": 0, "new": 0})
            c["total"] += 1
            c["new"] += r["state"] == "new"
    return out


def log_run(con, fetched: int, inserted: int, errors: list) -> None:
    con.execute("INSERT INTO runs (started, fetched, inserted, errors) VALUES (?,?,?,?)",
                (dt.datetime.now().isoformat(timespec="seconds"), fetched, inserted,
                 json.dumps(errors, ensure_ascii=False)))
    con.commit()
