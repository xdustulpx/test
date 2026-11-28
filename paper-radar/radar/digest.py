"""Daily Markdown digest of papers first seen on a given day."""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path


def _first_sentences(text: str, n: int = 2, limit: int = 320) -> str:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    s = " ".join(parts[:n])
    return s if len(s) <= limit else s[:limit].rsplit(" ", 1)[0] + " …"


def _authors(a: list) -> str:
    if not a:
        return ""
    return ", ".join(a[:3]) + (" 等" if len(a) > 3 else "")


def build_digest(con, cfg, day: str | None = None) -> str:
    day = day or dt.date.today().isoformat()
    rows = con.execute(
        "SELECT * FROM papers WHERE first_seen = ? AND score >= ? ORDER BY score DESC",
        (day, cfg.min_score)).fetchall()
    names = {t.id: t.name for t in cfg.topics}
    lines = [f"# 论文雷达 · {day}", ""]
    if not rows:
        lines += ["今天没有发现新的相关论文。", ""]
        return "\n".join(lines)

    lines += [f"今天新发现 **{len(rows)}** 篇相关论文（相关度 ≥ {cfg.min_score:g}）。", ""]
    groups: dict = {}
    for r in rows:
        groups.setdefault(r["best_topic"], []).append(r)
    order = [t.id for t in cfg.topics if t.id in groups]
    lines += ["| 方向 | 篇数 |", "|---|---|"] + [f"| {names[t]} | {len(groups[t])} |" for t in order] + [""]

    for t in order:
        lines += [f"## {names[t]}", ""]
        for r in groups[t]:
            matched = json.loads(r["matched"])
            kws = sorted({k for v in matched.values() for k in v})
            meta = " · ".join(x for x in (r["venue"], r["published"], _authors(json.loads(r["authors"]))) if x)
            lines.append(f"- **[{r['title']}]({r['url']})**  ")
            lines.append(f"  {meta}  ")
            lines.append(f"  相关度 {r['score']:g} · 命中：{', '.join(kws)}")
            if r["abstract"]:
                lines.append(f"  > {_first_sentences(r['abstract'])}")
            lines.append("")
    return "\n".join(lines)


def write_digest(con, cfg, day: str | None = None) -> Path:
    day = day or dt.date.today().isoformat()
    cfg.digest_dir.mkdir(parents=True, exist_ok=True)
    path = cfg.digest_dir / f"{day}.md"
    path.write_text(build_digest(con, cfg, day), encoding="utf-8")
    return path
