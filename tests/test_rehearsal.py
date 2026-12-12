"""Run with python -B -m tests.test_rehearsal to print synthetic observations."""
from contextlib import closing
from datetime import date, datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from care_circle.core import (Settings, connect, ingest_coverage, ingest_event, init_db,
                              review, timestamp, view)
from care_circle.demo import build
from care_circle.views import render


DATA = json.loads(Path(__file__).with_name("rehearsal.json").read_text(encoding="utf-8"))
CASES = {case["id"]: case for case in DATA["cases"]}
SETTINGS = Settings.read(DATA["settings"])


def instant(key):
    return timestamp(CASES[key].get("at", DATA["at"]))


def load(db, key):
    for name in CASES[key]["use"]:
        source, route, body = DATA["inputs"][name]
        receive = {"events": ingest_event, "coverage": ingest_coverage}[route]
        receive(db, SETTINGS.sources[source], body, instant(key))


def dashboard(db, key):
    day = CASES[key].get("day")
    now = instant(key)
    selected = date.fromisoformat(day) if day else datetime.fromtimestamp(now, SETTINGS.zone).date()
    return view(db, SETTINGS, now, selected)


def snapshot(model):
    notice = model["notice"] or {}
    return [model["latest"], model["updated"], model["status"],
            notice.get("time"), notice.get("state"), notice.get("independent")]


def replay(key):
    with closing(connect(":memory:")) as db:
        init_db(db)
        load(db, key)
        return dashboard(db, key)


class RehearsalTests(unittest.TestCase):
    def test_offline_observations(self):
        self.assertEqual(set(CASES), set("ABCDEFGHIJ"))
        for key, case in CASES.items():
            with self.subTest(case=key):
                self.assertEqual(snapshot(replay(key)), case["observed"])

    def test_real_demo_with_synthetic_data(self):
        with TemporaryDirectory() as directory:
            settings, paths, now = build(Path(directory))
            day = datetime.fromtimestamp(now, settings.zone)
            self.assertEqual(day.strftime("%H:%M"), "14:40")
            for name, expected in [
                ("quiet", CASES["A"]["observed"]), ("gap", CASES["B"]["observed"]),
                ("sos", ["14:12", "14:35", "recent", "14:36", "pending", True]),
                ("normal", ["14:12", "14:35", "recent", None, None, None]),
            ]:
                with self.subTest(name=name), closing(connect(paths[name])) as db:
                    self.assertEqual(snapshot(view(db, settings, now, day.date())), expected)

    def test_direct_signal_survives_gap_and_duplicate(self):
        model = replay("C")
        self.assertEqual(len(model["events"]), 2)
        html = render(model | dict(demo=False, scenario="normal", csrf="synthetic"))
        for text in ("记录未收齐", "收到主动求助", "我来联系", "14:36"):
            self.assertIn(text, html)
        self.assertNotIn("活动间隔提醒", html)

    def test_original_review_flow_and_backlogged_quiet(self):
        with closing(connect(":memory:")) as db:
            init_db(db)
            load(db, "D")
            direct = dashboard(db, "D")["notice"]
            review(db, direct["id"], "claim", instant("D"), settings=SETTINGS, actor="甲", revision=0)
            self.assertEqual(dashboard(db, "D")["notice"]["state"], "claimed")
            review(db, direct["id"], "contact", instant("D"), settings=SETTINGS, actor="甲", revision=1)
            self.assertEqual(len(dashboard(db, "D")["notices"]), 2)
            review(db, direct["id"], "finish", instant("D"), settings=SETTINGS, actor="甲", revision=2)
            self.assertEqual(snapshot(dashboard(db, "D")), CASES["A"]["observed"])

    def test_recovery_with_and_without_new_motion(self):
        with closing(connect(":memory:")) as db:
            init_db(db)
            for key in "BEF":
                load(db, key)
                model = dashboard(db, key)
                self.assertEqual(snapshot(model), CASES[key]["observed"])
                self.assertFalse(model["sources"][0]["complete"])
        self.assertFalse(replay("G")["sources"][0]["complete"])

    def test_main_and_secondary_have_different_scopes(self):
        settings = Settings.read(DATA["settings"] | {"sources": DATA["settings"]["sources"] + [
            dict(id="yard", kind="camera", label="室外镜头", zone="院子", primary=False)]})
        with closing(connect(":memory:")) as db:
            init_db(db)
            load(db, "A")
            ingest_event(db, settings.sources["yard"], dict(DATA["inputs"]["new"][2], kind="person"),
                         instant("A"))
            model = view(db, settings, instant("A"), date(2030, 1, 12))
            self.assertEqual(snapshot(model), ["10:20", "14:35", "quiet", "12:20", "pending", False])

    def test_two_primary_sources_require_common_coverage(self):
        settings = Settings.read(DATA["settings"] | {"sources": DATA["settings"]["sources"] + [
            dict(id="second", kind="pir", label="过道感应", zone="过道", primary=True)]})
        with closing(connect(":memory:")) as db:
            init_db(db)
            load(db, "A")
            def current():
                return view(db, settings, instant("A"), date(2030, 1, 12))
            self.assertEqual(current()["status"], "gap")
            second = settings.sources["second"]
            ingest_coverage(db, second, DATA["inputs"]["stale"][2], instant("A"))
            self.assertEqual(snapshot(current()), CASES["B"]["observed"])
            ingest_coverage(db, second, DATA["inputs"]["fresh"][2], instant("A"))
            self.assertEqual(snapshot(current()), CASES["A"]["observed"])

    def test_exact_freshness_and_quiet_boundaries(self):
        for latest, end, status in [("12:30:00", "14:30:00", "quiet"),
                                    ("12:30:01", "14:30:00", "recent"),
                                    ("10:20:00", "14:29:59", "gap")]:
            with self.subTest(latest=latest, end=end), closing(connect(":memory:")) as db:
                init_db(db)
                source = SETTINGS.sources["hall"]
                motion = dict(DATA["inputs"]["motion"][2], occurred_at=f"2030-01-12T{latest}+08:00")
                span = dict(DATA["inputs"]["fresh"][2], end=f"2030-01-12T{end}+08:00")
                ingest_event(db, source, motion, instant("A"))
                ingest_coverage(db, source, span, instant("A"))
                self.assertEqual(dashboard(db, "A")["status"], status)

    def test_two_independent_signals_are_both_actionable(self):
        settings = Settings.read(DATA["settings"] | {"sources": DATA["settings"]["sources"] + [
            dict(id="radar", kind="radar", label="雷达", zone="走廊", primary=False)]})
        with closing(connect(":memory:")) as db:
            init_db(db)
            load(db, "C")
            body = dict(event_id="fall-1", kind="possible_fall", occurred_at="2030-01-12T14:37:00+08:00")
            ingest_event(db, settings.sources["radar"], body, instant("C"))
            model = view(db, settings, instant("C"), date(2030, 1, 12))
            self.assertEqual([i["kind"] for i in model["notices"]], ["sos", "possible_fall"])
            self.assertEqual(model["events"][1]["label"], "主动求助")
            self.assertEqual(model["status"], "gap")

    def test_midnight_claim_persists_after_reopen(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.sqlite3"
            with closing(connect(path)) as db:
                init_db(db)
                load(db, "H")
                first = dashboard(db, "H")["notice"]
                review(db, first["id"], "claim", instant("H"), settings=SETTINGS, actor="甲", revision=0)
            with closing(connect(path)) as db:
                yesterday = dashboard(db, "J")["notice"]
                self.assertEqual((yesterday["id"], yesterday["state"]), (first["id"], "claimed"))
                self.assertEqual(dashboard(db, "I")["notice"], yesterday)

    def test_target_open_sos_is_visible_across_midnight(self):
        with closing(connect(":memory:")) as db:
            init_db(db)
            load(db, "H")
            uid = dashboard(db, "H")["notice"]["id"]
            self.assertEqual((dashboard(db, "I")["notice"] or {}).get("id"), uid)


if __name__ == "__main__":
    print("case  latest  update  status  notice  state  direct")
    for key in CASES:
        print(key, *("-" if v is None else v for v in snapshot(replay(key))), sep="  ")
    unittest.main(verbosity=2)
