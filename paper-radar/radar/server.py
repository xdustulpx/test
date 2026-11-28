"""Local JSON API + web page. Binds to 127.0.0.1 only: nothing is exposed to your network."""
from __future__ import annotations

import json
import re
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import db

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def make_handler(cfg, con):
    web_dir = cfg.root / "web"
    topic_ids = {t.id for t in cfg.topics}
    lock = threading.Lock()  # one sqlite connection shared by request threads

    class Handler(BaseHTTPRequestHandler):
        server_version = "paper-radar"

        def log_message(self, fmt, *args):  # quiet
            pass

        def _send(self, status, body: bytes, ctype: str):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, status=HTTPStatus.OK):
            self._send(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _err(self, status, msg):
            self._json({"error": msg}, status)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 10_000:
                raise ValueError("body too large")
            return json.loads(self.rfile.read(n) or b"{}")

        # -------------------------------------------------------------- GET
        def do_GET(self):
            u = urlparse(self.path)
            qs = {k: v[-1] for k, v in parse_qs(u.query).items()}
            try:
                if u.path in ("/", "/index.html"):
                    return self._send(HTTPStatus.OK, (web_dir / "index.html").read_bytes(), "text/html; charset=utf-8")
                if u.path == "/api/topics":
                    with lock:
                        counts = db.topic_counts(con, cfg.min_score)
                    return self._json([{"id": t.id, "name": t.name, **counts.get(t.id, {"total": 0, "new": 0})}
                                       for t in cfg.topics])
                if u.path == "/api/papers":
                    topic = qs.get("topic") or None
                    if topic and topic not in topic_ids:
                        return self._err(HTTPStatus.BAD_REQUEST, "unknown topic")
                    limit = max(1, min(int(qs.get("limit", 50)), 200))
                    with lock:
                        total, items = db.query(
                            con, topic=topic, state=qs.get("state"), q=(qs.get("q") or "").strip() or None,
                            min_score=float(qs.get("min_score", cfg.min_score)), starred=qs.get("starred") == "1",
                            sort=qs.get("sort", "score"), limit=limit, offset=max(0, int(qs.get("offset", 0))))
                    return self._json({"total": total, "items": items})
                if u.path == "/api/stats":
                    with lock:
                        r = con.execute("SELECT COUNT(*) n, MAX(first_seen) last FROM papers").fetchone()
                        run = con.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
                    return self._json({"papers": r["n"], "last_seen": r["last"], "min_score": cfg.min_score,
                                       "last_run": dict(run) if run else None})
                if u.path == "/api/digests":
                    files = sorted(cfg.digest_dir.glob("*.md"), reverse=True) if cfg.digest_dir.exists() else []
                    return self._json([f.stem for f in files if DATE_RE.match(f.stem)][:60])
                if u.path.startswith("/api/digests/"):
                    day = u.path.rsplit("/", 1)[-1]
                    f = cfg.digest_dir / f"{day}.md"
                    if not DATE_RE.match(day) or not f.exists():
                        return self._err(HTTPStatus.NOT_FOUND, "no digest for that day")
                    return self._send(HTTPStatus.OK, f.read_bytes(), "text/markdown; charset=utf-8")
                return self._err(HTTPStatus.NOT_FOUND, "not found")
            except ValueError as e:
                return self._err(HTTPStatus.BAD_REQUEST, str(e))

        # -------------------------------------------------------------- POST
        def do_POST(self):
            u = urlparse(self.path)
            try:
                body = self._body()
                uid = str(body.get("uid", ""))
                with lock:
                    if u.path == "/api/papers/state":
                        ok = db.set_state(con, uid, str(body.get("state", "")))
                    elif u.path == "/api/papers/star":
                        ok = db.set_starred(con, uid, bool(body.get("starred")))
                    else:
                        return self._err(HTTPStatus.NOT_FOUND, "not found")
                if not ok:
                    return self._err(HTTPStatus.NOT_FOUND, "no such paper")
                return self._json({"ok": True})
            except (ValueError, json.JSONDecodeError) as e:
                return self._err(HTTPStatus.BAD_REQUEST, str(e))

    return Handler


def make_server(cfg, con, port: int = 8765, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(cfg, con))
