"""Run with:  python3 -m unittest discover -s tests   (from the paper-radar folder)"""
from __future__ import annotations

import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from radar import db
from radar.config import load_config
from radar.digest import build_digest
from radar.models import Paper, clean_text
from radar.pipeline import ingest, rescore
from radar.scoring import Scorer, compile_phrase
from radar.server import make_server
from radar.sources import arxiv_query, parse_arxiv, parse_crossref

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures"


def make_cfg(tmp: Path):
    raw = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    raw["db_path"] = str(tmp / "t.sqlite3")
    raw["digest_dir"] = str(tmp / "digests")
    p = tmp / "config.json"
    p.write_text(json.dumps(raw), encoding="utf-8")
    cfg = load_config(p)
    cfg.root = ROOT  # serve the real web/ folder
    return cfg


def paper(uid, title, abstract="", **kw):
    return Paper(uid=uid, source=kw.pop("source", "arxiv"), title=title, abstract=abstract, **kw)


class TextCleaning(unittest.TestCase):
    def test_crossref_markup_and_newlines(self):
        raw = "A 100.8-dB-SNDR 8.17-\n                    <i>μ</i>\n                    W MASH 2-1 Delta–Sigma"
        self.assertEqual(clean_text(raw), "A 100.8-dB-SNDR 8.17-μW MASH 2-1 Delta–Sigma")

    def test_entities(self):
        self.assertEqual(clean_text("Q &amp; A <sub>x</sub>"), "Q & A x")


class Parsing(unittest.TestCase):
    def test_arxiv_fixture(self):
        ps = parse_arxiv((FIX / "arxiv_sample.xml").read_bytes())
        self.assertEqual(len(ps), 3)
        for p in ps:
            self.assertTrue(p.uid.startswith("arxiv:"))
            self.assertNotRegex(p.uid, r"v\d+$")
            self.assertRegex(p.published, r"^\d{4}-\d{2}-\d{2}$")
            self.assertTrue(p.title and p.abstract and p.authors)
            self.assertTrue(p.url.startswith("https://arxiv.org/abs/"))

    def test_crossref_fixture(self):
        data = json.loads((FIX / "crossref_sample.json").read_text(encoding="utf-8"))
        ps = parse_crossref(data, "IEEE JSSC")
        self.assertEqual(len(ps), 3)
        self.assertTrue(all(p.uid.startswith("doi:10.1109/") for p in ps))
        self.assertTrue(all(p.venue == "IEEE JSSC" and p.url.startswith("https://doi.org/") for p in ps))
        self.assertIn("8.17-μW", ps[0].title)
        self.assertNotIn("<i>", ps[0].title)

    def test_arxiv_query_is_or_of_phrases(self):
        self.assertEqual(arxiv_query(["LDO", "buck converter"]), 'all:"LDO" OR all:"buck converter"')


class Scoring(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.s = Scorer(make_cfg(self.tmp))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_hyphen_space_plural_and_unicode_dash(self):
        rx = compile_phrase("low-dropout")
        for t in ("low-dropout", "low dropout", "Low-Dropout", "lowdropout"):
            self.assertTrue(rx.search(t), t)
        self.assertTrue(compile_phrase("buck converter").search("Buck Converters"))
        self.assertGreater(self.s.score("A 12V–5V DC–DC converter").total, 0)

    def test_acronyms_are_case_sensitive(self):
        self.assertTrue(compile_phrase("COT").search("A COT buck"))
        self.assertFalse(compile_phrase("COT").search("cot"))
        self.assertTrue(compile_phrase("LDO").search("Two LDOs in parallel"))
        self.assertFalse(compile_phrase("LDO").search("SOLDOUT"))

    def test_title_counts_double(self):
        a = self.s.score("A capacitor-less LDO", "")
        b = self.s.score("A regulator", "We present a capacitor-less LDO.")
        self.assertEqual(a.topics["ldo"], 2 * b.topics["ldo"])

    def test_off_domain_penalty(self):
        on = self.s.score("A Boost Converter for Fast Transient Response")
        off = self.s.score("Voltage Control for Boost Converters in DC Microgrids")
        self.assertLess(off.total, on.total)
        self.assertLess(off.total, 4)

    def test_irrelevant_scores_zero(self):
        r = self.s.score("A 28-GHz phased-array transceiver", "We present a CMOS transceiver.")
        self.assertEqual(r.total, 0)
        self.assertIsNone(r.best_topic)

    def test_supporting_keywords_need_a_core_hit(self):
        # real false positives from TCAS-I and TPEL
        self.assertEqual(self.s.score("A W-Band LNA Using Capacitorless Magnetically Coupled Resonator").total, 0)
        self.assertEqual(self.s.score("Predictive Control for Electrolytic Capacitorless Vienna Rectifiers").total, 0)
        both = self.s.score("A Capacitorless LDO With High PSRR")
        self.assertEqual(set(both.matched["ldo"]), {"LDO", "capacitor-less", "PSRR"})

    def test_harvesting_needs_circuit_context(self):
        self.assertEqual(self.s.score("Frequency tuning of self-powered piezoelectric tuned mass dampers",
                                      "An energy harvesting damper for bridges.").total, 0)
        r = self.s.score("A 65-nm CMOS thermoelectric energy harvester with 50-mV cold-start")
        self.assertEqual(r.best_topic, "harvest")
        self.assertGreaterEqual(r.total, 4)

    def test_wide_bandgap_is_not_a_bandgap_reference(self):
        self.assertLess(self.s.score("Integrated Robustness Test Systems of Wide Bandgap Power Devices").total, 4)
        self.assertGreaterEqual(self.s.score("A 3-ppm/°C Bandgap Reference").total, 4)

    def test_best_topic(self):
        r = self.s.score("A 0.6-V bandgap voltage reference with curvature compensation")
        self.assertEqual(r.best_topic, "ref")


class Storage(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg = make_cfg(self.tmp)
        self.con = db.connect(self.cfg.db_path)

    def tearDown(self):
        self.con.close()
        shutil.rmtree(self.tmp)

    def test_refetch_keeps_user_state(self):
        p = paper("arxiv:1", "A capacitor-less LDO")
        self.assertEqual(ingest(self.con, self.cfg, [p], today="2026-11-01"), 1)
        db.set_state(self.con, "arxiv:1", "want")
        db.set_starred(self.con, "arxiv:1", True)
        p.title = "A capacitor-less LDO (revised)"
        self.assertEqual(ingest(self.con, self.cfg, [p], today="2026-11-02"), 0)
        r = self.con.execute("SELECT * FROM papers").fetchone()
        self.assertEqual((r["state"], r["starred"], r["first_seen"]), ("want", 1, "2026-11-01"))
        self.assertIn("revised", r["title"])

    def test_duplicates_in_one_batch(self):
        p = paper("doi:10.1/x", "A buck converter", source="crossref")
        self.assertEqual(ingest(self.con, self.cfg, [p, p]), 1)

    def test_query_filters(self):
        ingest(self.con, self.cfg, [paper("a", "A capacitor-less LDO"), paper("b", "A bandgap voltage reference"),
                                    paper("c", "A phased array")])
        total, items = db.query(self.con, topic="ldo", min_score=self.cfg.min_score)
        self.assertEqual([i["uid"] for i in items], ["a"])
        db.set_state(self.con, "b", "read")
        self.assertEqual(db.query(self.con, state="read")[0], 1)
        self.assertEqual(db.query(self.con, q="bandgap")[0], 1)
        with self.assertRaises(ValueError):
            db.set_state(self.con, "a", "bogus")

    def test_rescore_after_config_change(self):
        ingest(self.con, self.cfg, [paper("a", "A capacitor-less LDO")])
        self.cfg.topics[0].keywords = [["something else", 1]]
        rescore(self.con, self.cfg)
        self.assertEqual(self.con.execute("SELECT score FROM papers").fetchone()[0], 0)

    def test_digest(self):
        ingest(self.con, self.cfg, [paper("a", "A capacitor-less LDO", "First. Second. Third.", url="https://x/a"),
                                    paper("b", "A 4-phase buck converter", url="https://x/b")], today="2026-11-28")
        md = build_digest(self.con, self.cfg, "2026-11-28")
        self.assertIn("**2** 篇", md)
        self.assertIn("## LDO 线性稳压器", md)
        self.assertIn("[A capacitor-less LDO](https://x/a)", md)
        self.assertIn("> First. Second.", md)
        self.assertNotIn("Third", md)
        self.assertIn("没有发现", build_digest(self.con, self.cfg, "2026-01-01"))


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.cfg = make_cfg(cls.tmp)
        cls.con = db.connect(cls.cfg.db_path)
        ingest(cls.con, cls.cfg, [paper("arxiv:1", "A capacitor-less LDO"), paper("arxiv:2", "A buck converter")])
        cls.srv = make_server(cls.cfg, cls.con, port=0)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.con.close()
        shutil.rmtree(cls.tmp)

    def get(self, path):
        with urllib.request.urlopen(self.base + path) as r:
            return r.status, r.headers.get("Content-Type"), r.read()

    def post(self, path, body):
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())

    def test_index_page(self):
        s, ct, body = self.get("/")
        self.assertEqual(s, 200)
        self.assertIn("text/html", ct)
        self.assertIn("论文雷达".encode(), body)

    def test_topics_and_papers(self):
        topics = json.loads(self.get("/api/topics")[2])
        self.assertEqual({t["id"]: t["total"] for t in topics}["ldo"], 1)
        r = json.loads(self.get("/api/papers?topic=dcdc")[2])
        self.assertEqual([i["uid"] for i in r["items"]], ["arxiv:2"])

    def test_state_roundtrip(self):
        self.assertTrue(self.post("/api/papers/state", {"uid": "arxiv:1", "state": "want"})["ok"])
        r = json.loads(self.get("/api/papers?state=want")[2])
        self.assertEqual(r["total"], 1)
        self.post("/api/papers/star", {"uid": "arxiv:1", "starred": True})
        self.assertEqual(json.loads(self.get("/api/papers?starred=1")[2])["total"], 1)

    def test_bad_requests(self):
        for path in ("/api/papers?topic=%27%3Bdrop", "/api/digests/../../etc"):
            with self.assertRaises(urllib.error.HTTPError) as cm:
                self.get(path)
            self.assertIn(cm.exception.code, (400, 404))
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.post("/api/papers/state", {"uid": "arxiv:1", "state": "bogus"})
        self.assertEqual(cm.exception.code, 400)
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.post("/api/papers/state", {"uid": "nope", "state": "read"})
        self.assertEqual(cm.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
