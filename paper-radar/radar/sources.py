"""Fetchers for arXiv (Atom API) and Crossref (IEEE journal metadata)."""
from __future__ import annotations

import datetime as dt
import json
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET

from .models import Paper, clean_text
from .netutil import http_get

ARXIV_API = "https://export.arxiv.org/api/query"
CROSSREF_API = "https://api.crossref.org/journals/{issn}/works"
NS = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


# ---------------------------------------------------------------- arXiv
def arxiv_query(terms: list) -> str:
    return " OR ".join(f'all:"{t}"' for t in terms)


def parse_arxiv(xml_bytes: bytes) -> list:
    root = ET.fromstring(xml_bytes)
    out = []
    for e in root.findall("a:entry", NS):
        raw_id = (e.findtext("a:id", "", NS) or "").rsplit("/abs/", 1)[-1]
        if not raw_id:
            continue
        aid = re.sub(r"v\d+$", "", raw_id)
        pdf = ""
        url = f"https://arxiv.org/abs/{aid}"
        for link in e.findall("a:link", NS):
            if link.get("title") == "pdf":
                pdf = link.get("href", "")
        prim = e.find("arxiv:primary_category", NS)
        out.append(Paper(
            uid=f"arxiv:{aid}",
            source="arxiv",
            title=clean_text(e.findtext("a:title", "", NS)),
            abstract=clean_text(e.findtext("a:summary", "", NS)),
            authors=[clean_text(a.findtext("a:name", "", NS)) for a in e.findall("a:author", NS)],
            venue="arXiv" + (f" · {prim.get('term')}" if prim is not None else ""),
            published=(e.findtext("a:published", "", NS) or "")[:10],
            url=url,
            pdf_url=pdf,
        ))
    return out


def fetch_arxiv(cfg, since: dt.date, log=print) -> list:
    src = cfg.sources.get("arxiv", {})
    max_results = int(src.get("max_results", 300))
    q = arxiv_query(cfg.arxiv_query_terms)
    papers, start, page = [], 0, 100
    while start < max_results:
        params = urllib.parse.urlencode({
            "search_query": q, "start": start, "max_results": min(page, max_results - start),
            "sortBy": "submittedDate", "sortOrder": "descending",
        }, quote_via=urllib.parse.quote)
        batch = parse_arxiv(http_get(f"{ARXIV_API}?{params}"))
        fresh = [p for p in batch if p.published and p.published >= since.isoformat()]
        papers.extend(fresh)
        if len(batch) < page or len(fresh) < len(batch):
            break
        start += page
        time.sleep(3.1)  # arXiv API etiquette: one request every 3 seconds
    log(f"  arXiv：{len(papers)} 篇（{since} 之后提交）")
    return papers


# ---------------------------------------------------------------- Crossref
def _date_from_parts(obj) -> str:
    parts = (obj or {}).get("date-parts", [[]])[0]
    return "-".join(f"{p:02d}" if i else str(p) for i, p in enumerate(parts))


def parse_crossref(data: dict, venue: str) -> list:
    out = []
    for it in data.get("message", {}).get("items", []):
        doi = it.get("DOI", "").lower()
        title = clean_text((it.get("title") or [""])[0])
        if not doi or not title:
            continue
        authors = [clean_text(f"{a.get('given', '')} {a.get('family', '')}") for a in it.get("author", [])]
        created = (it.get("created") or {}).get("date-time", "")[:10]
        out.append(Paper(
            uid=f"doi:{doi}",
            source="crossref",
            title=title,
            abstract=clean_text(it.get("abstract", "")),
            authors=[a for a in authors if a],
            venue=venue or clean_text((it.get("container-title") or [""])[0]),
            published=created or _date_from_parts(it.get("published")),
            url=f"https://doi.org/{doi}",
        ))
    return out


def fetch_crossref(cfg, since: dt.date, log=print) -> list:
    src = cfg.sources.get("crossref", {})
    rows = min(int(src.get("rows_per_journal", 300)), 1000)
    papers = []
    for j in src.get("journals", []):
        cursor, got = "*", []
        while True:
            params = urllib.parse.urlencode({
                "filter": f"from-created-date:{since.isoformat()},type:journal-article",
                "rows": rows, "cursor": cursor, "sort": "created", "order": "desc",
                "select": "DOI,title,author,container-title,published,created,abstract,URL",
            })
            data = json.loads(http_get(CROSSREF_API.format(issn=j["issn"]) + "?" + params))
            batch = parse_crossref(data, j.get("name", ""))
            got.extend(batch)
            cursor = data.get("message", {}).get("next-cursor")
            if len(batch) < rows or not cursor or len(got) >= 2000:
                break
            time.sleep(1)
        log(f"  {j.get('name', j['issn'])}：{len(got)} 篇")
        papers.extend(got)
        time.sleep(1)
    return papers


def fetch_all(cfg, days: int | None = None, only: str | None = None, log=print) -> tuple:
    """Return (papers, errors). A failing source is reported, the others still run."""
    since = dt.date.today() - dt.timedelta(days=days if days is not None else cfg.lookback_days)
    papers, errors = [], []
    for name, fn in (("arxiv", fetch_arxiv), ("crossref", fetch_crossref)):
        if only and only != name:
            continue
        if not cfg.sources.get(name, {}).get("enabled", True):
            continue
        try:
            papers.extend(fn(cfg, since, log=log))
        except Exception as e:  # keep going with other sources
            errors.append(f"{name}: {e}")
            log(f"  ✗ {name} 抓取失败：{e}")
    return papers, errors
