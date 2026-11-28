"""Command line: python3 -m radar <command>"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import webbrowser

from . import db
from .config import load_config
from .digest import write_digest
from .pipeline import fetch_and_store, rescore


def _stamp(msg: str) -> None:
    print(f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def cmd_doctor(cfg, args) -> int:
    from .netutil import RadarNetworkError, http_get
    ok = True
    v = sys.version_info
    good = v >= (3, 9)
    ok &= good
    print(f"{'✓' if good else '✗'} Python {v.major}.{v.minor}.{v.micro}" + ("" if good else "（需要 3.9 或更高）"))
    try:
        con = db.connect(cfg.db_path)
        con.execute("SELECT 1")
        print(f"✓ 数据库可写：{cfg.db_path}")
        has_json = con.execute("SELECT json_extract('{\"a\":1}', '$.a')").fetchone()[0] == 1
        print(f"{'✓' if has_json else '✗'} SQLite JSON 支持")
        ok &= has_json
    except Exception as e:
        ok = False
        print(f"✗ 数据库不可用：{e}")
    for name, url in (("arXiv", "https://export.arxiv.org/api/query?search_query=all:LDO&max_results=1"),
                      ("Crossref", "https://api.crossref.org/journals/0018-9200")):
        try:
            http_get(url, timeout=20, retries=1)
            print(f"✓ 能访问 {name}")
        except RadarNetworkError as e:
            ok = False
            print(f"✗ 访问 {name} 失败：{e}")
    print("\n一切正常，可以运行 python3 -m radar run" if ok else "\n有检查项没通过，按上面的提示处理后再试。")
    return 0 if ok else 1


def cmd_fetch(cfg, args) -> int:
    con = db.connect(cfg.db_path)
    _stamp("开始抓取…")
    r = fetch_and_store(con, cfg, days=args.days, only=args.source, log=lambda m: _stamp(m))
    _stamp(f"抓到 {r['fetched']} 篇，其中 {r['new']} 篇是新的；今天新增的相关论文 {r['relevant_today']} 篇")
    return 1 if r["errors"] and not r["fetched"] else 0


def cmd_digest(cfg, args) -> int:
    con = db.connect(cfg.db_path)
    path = write_digest(con, cfg, args.date)
    _stamp(f"摘要已写入 {path}")
    return 0


def cmd_run(cfg, args) -> int:
    code = cmd_fetch(cfg, args)
    args.date = None
    cmd_digest(cfg, args)
    return code


def cmd_rescore(cfg, args) -> int:
    con = db.connect(cfg.db_path)
    n = rescore(con, cfg)
    _stamp(f"已按当前 config.json 重新打分 {n} 篇")
    return 0


def cmd_serve(cfg, args) -> int:
    from .server import make_server
    con = db.connect(cfg.db_path)
    srv = make_server(cfg, con, port=args.port)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"论文雷达已启动：{url}  （Ctrl+C 退出）", flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python3 -m radar", description="电源 IC 论文雷达")
    p.add_argument("--config", help="配置文件路径（默认是项目里的 config.json）")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor", help="检查 Python、数据库和网络是否就绪")
    f = sub.add_parser("fetch", help="抓取最近的论文并打分入库")
    for sp in (f, sub.add_parser("run", help="抓取 + 生成今天的摘要（定时任务用这个）")):
        sp.add_argument("--days", type=int, help="往回看几天（默认取 config.json 的 lookback_days）")
        sp.add_argument("--source", choices=["arxiv", "crossref"], help="只抓一个来源")
    d = sub.add_parser("digest", help="生成某天的 Markdown 摘要")
    d.add_argument("--date", help="YYYY-MM-DD，默认今天")
    sub.add_parser("rescore", help="改了关键词后，对库里所有论文重新打分")
    s = sub.add_parser("serve", help="启动本地网页和 API")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    args = p.parse_args(argv)
    cfg = load_config(args.config)
    return {"doctor": cmd_doctor, "fetch": cmd_fetch, "run": cmd_run, "digest": cmd_digest,
            "rescore": cmd_rescore, "serve": cmd_serve}[args.cmd](cfg, args)
