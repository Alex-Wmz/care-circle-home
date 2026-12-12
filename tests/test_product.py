"""Offline concurrency, persistence, observation and HTTP contract checks."""
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, timedelta
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import re
from secrets import token_hex
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
import time
import unittest
from urllib.parse import urlencode

from care_circle.__main__ import Handler, Plans, members
from care_circle.core import (connect, ingest_event, init_db, prune, review, routine,
                              Settings, view)
from care_circle.workflow import Conflict
from tests.test_rehearsal import DATA, dashboard, instant, load, SETTINGS
from tests.export_rehearsal import export


class ProductTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "test.sqlite3"
        self.db = connect(self.path)
        self.addCleanup(self.db.close)
        init_db(self.db)
        load(self.db, "H")
        self.uid = dashboard(self.db, "H")["notice"]["id"]

    def act(self, action, rev, actor="a", key="I", db=None):
        review(db or self.db, self.uid, action, instant(key), settings=SETTINGS,
               actor=actor, revision=rev)

    def test_concurrent_claim(self):
        barrier = Barrier(2)
        def compete(actor):
            with closing(connect(self.path)) as db:
                barrier.wait(timeout=5)
                try:
                    self.act("claim", 0, actor, db=db)
                    return actor
                except Conflict:
                    return None
        with ThreadPoolExecutor(2) as pool:
            winners = list(filter(None, pool.map(compete, ["a","b"])))
        self.assertEqual(winners, [dashboard(self.db, "I")["notice"]["owner"]])

    def test_read_is_not_claim_transfer_requires_acceptance(self):
        self.act("read", 0)
        self.act("read", 0)
        self.assertEqual(dashboard(self.db, "H")["notice"]["state"], "pending")
        self.act("claim", 0)
        with self.assertRaises(Conflict):
            self.act("contact", 1, "b")
        self.act("miss", 1)
        self.act("retry", 2)
        self.act("offer", 3)
        self.assertEqual(dashboard(self.db, "I")["notice"]["owner"], "a")
        self.act("take", 4, "b")
        with self.assertRaises(Conflict):
            self.act("contact", 4)
        self.act("contact", 5, "b")
        self.assertEqual(dashboard(self.db, "I")["notice"]["state"], "contacted")
        self.act("finish", 6, "b")
        self.assertIsNone(dashboard(self.db, "J")["notice"])
        self.act("reopen", 7)
        self.assertEqual(len(dashboard(self.db, "I")["notice"]["history"]), 9)

    def test_restarted_missed_unanswered_survives_raw_retention(self):
        self.act("claim", 0, key="H")
        self.act("miss", 1, key="H")
        prune(self.db, instant("I"))
        with closing(connect(self.path)) as db:
            init_db(db)
            item = dashboard(db,"I")["notice"]
            self.assertEqual((item["state"],item["owner"]), ("missed","a"))
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0],0)

    def test_legacy_marker_cannot_close_request(self):
        with self.db:
            self.db.execute("INSERT INTO reviews VALUES (?, 'contacted', ?)", (self.uid,instant("H")))
        init_db(self.db)
        self.assertEqual(dashboard(self.db, "I")["notice"]["state"], "legacy")
        self.act("take", 1)

    def test_delayed_and_older_than_timeline(self):
        for index in range(65):
            ingest_event(self.db, SETTINGS.sources["hall"], dict(event_id=f"e{index}",kind="motion",
                         occurred_at="2030-01-13T00:00:30+08:00"),instant("I"))
        payload = dict(event_id="late", kind="sos", occurred_at="2030-01-12T23:56:00+08:00")
        for _ in range(2):
            ingest_event(self.db, SETTINGS.sources["help"], payload, instant("I"))
        current = dashboard(self.db, "I")
        self.assertEqual(len(current["events"]), 60)
        self.assertEqual([i["time"] for i in current["notices"]], ["23:56","23:59"])

    def test_quiet_work_persists_after_new_motion(self):
        load(self.db, "A")
        self.uid = dashboard(self.db,"A")["notice"]["id"]
        self.act("claim",0,key="A")
        load(self.db,"G")
        self.assertEqual(dashboard(self.db,"G")["notice"]["state"], "claimed")
        self.assertIn(self.uid, [n["id"] for n in dashboard(self.db,"I")["notices"]])

    def test_routine_complete_days_span_samples_and_median(self):
        today = date(2030,1,12)
        for age in range(0,6):
            start = int(datetime.combine(today-timedelta(days=age), datetime.min.time(), SETTINGS.zone).timestamp())
            with self.db:
                self.db.execute("INSERT INTO coverage VALUES ('hall',?,?)",(start,start+86400-(age==3)))
                for n,hour in enumerate([6+age, 10 if age==4 else 21-age]):
                    self.db.execute("INSERT INTO events VALUES ('hall',?,?,'motion')",
                                    (f"{age}-{n}",start+hour*3600))
            if age==4:
                self.assertIsNone(routine(self.db,SETTINGS,today)["first"])
        result = routine(self.db, SETTINGS, today)
        self.assertEqual((result["count"],result["first"],result["last"]), (3,"08:00","19:00"))

    def test_event_only_and_primary_after_cutoff(self):
        settings = Settings.read(DATA["settings"] | {"sources": DATA["settings"]["sources"][1:]})
        model = view(self.db, settings, instant("I"), date(2030,1,13))
        self.assertEqual((model["status"], model["notice"]["kind"]), ("events", "sos"))
        with self.assertRaises(ValueError):
            Settings.read(DATA["settings"] | {"sources": [DATA["settings"]["sources"][-1] | {"primary": True}]})
        load(self.db,"A")
        ingest_event(self.db, SETTINGS.sources["hall"], dict(event_id="late-coverage",kind="motion",
                     occurred_at="2030-01-12T14:39:00+08:00"), instant("A"))
        model = dashboard(self.db,"A")
        self.assertEqual((model["status"],model["continuous"],model["notice"]),("gap",False,None))

    def test_engine_export_is_reproducible(self):
        snapshot = Path(__file__).resolve().parents[1]/"docs"/"rehearsal-results.json"
        self.assertEqual(json.loads(snapshot.read_text(encoding="utf-8")),export())

    def test_loopback_ingest_identity_csrf_and_conflict(self):
        with self.db:
            self.db.execute("DELETE FROM followups")
        secret, password = token_hex(24), token_hex(16)
        accounts = members(json.dumps({"alice":password}))
        factory = partial(Handler, plans=Plans(SETTINGS, {"normal":self.path}, None),
                          accounts=accounts, token=secret, csrf=token_hex(24))
        server = ThreadingHTTPServer(("127.0.0.1",0),factory)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        basic = "Basic "+b64encode(f"alice:{password}".encode()).decode()
        def request(path, auth="", body=None, mime="application/json", extra=None):
            with closing(HTTPConnection("127.0.0.1",server.server_port,timeout=5)) as conn:
                conn.request("POST" if body else "GET", path, body=body,
                             headers={"Authorization":auth,"Content-Type":mime}|(extra or {}))
                reply = conn.getresponse()
                return reply.status,reply.read().decode()
        self.assertEqual(request("/")[0],401)
        self.assertEqual(request("/",basic,extra={"Host":"invalid.local"})[0],403)
        path = "/api/v1/sources/help/events"
        body = json.dumps(dict(event_id="test-http",kind="sos",
                              occurred_at=datetime.fromtimestamp(time.time()-5, SETTINGS.zone).isoformat()))
        self.assertEqual(request(path,basic,body)[0],401)
        for status in (201,200):
            self.assertEqual(request(path,"Bearer "+secret,body)[0],status)
        code,html = request("/?actor=other",basic)
        self.assertEqual(code,200)
        form = dict(re.findall(r'type="hidden" name="(\w+)" value="([^"]*)"',html))
        def post(data):
            return request("/review",basic,urlencode(data),"application/x-www-form-urlencoded")[0]
        form["action"]="claim"
        self.assertEqual(post(form|{"csrf":"wrong"}),400)
        self.assertEqual(post(form),303)
        self.assertEqual(post(form),409)
        self.assertIn("alice 正在联系", request("/",basic)[1])


if __name__=="__main__":
    unittest.main()
