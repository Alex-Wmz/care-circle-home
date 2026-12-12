from datetime import date
import unittest

from care_circle.core import (Settings, connect, ingest_coverage, ingest_event, init_db,
                              review, timestamp, view)
from care_circle.demo import DEMO
from care_circle.workflow import Conflict


TODAY = date(2030, 1, 12)


def local(hm):
    return f"{TODAY}T{hm}:00+08:00"


class RulesTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings.read(DEMO)
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)
        init_db(self.db)
        self.now = timestamp(local("14:40"))

    def coverage(self, begin, end, source="hall"):
        return ingest_coverage(self.db, self.settings.sources[source],
                               dict(start=local(begin), end=local(end)), self.now)

    def event(self, kind, at, uid="evt", source="hall"):
        return ingest_event(self.db, self.settings.sources[source],
                            dict(event_id=uid, kind=kind, occurred_at=local(at)), self.now)

    def model(self, day=TODAY, now=None):
        return view(self.db, self.settings, now or self.now, day)

    def test_missing_and_stale_data_do_not_create_a_quiet_notice(self):
        self.event("motion", "08:00")
        self.assertEqual(self.model()["status"], "gap")
        self.coverage("07:00", "13:59")
        self.assertEqual(self.model()["status"], "gap")
        self.assertIsNone(self.model()["notice"])

    def test_coverage_recovery_starts_a_new_observation_period(self):
        self.event("motion", "08:00")
        self.coverage("07:00", "11:00")
        self.coverage("13:00", "14:38")
        self.assertEqual(self.model()["status"], "gap")
        self.assertIsNone(self.model()["notice"])
        self.coverage("12:37", "13:00")
        self.assertEqual(self.model()["status"], "quiet")
        self.assertEqual(self.model()["notice"]["time"], "14:37")

    def test_door_event_is_context_and_review_is_stable(self):
        self.event("motion", "10:00")
        self.event("door_open", "14:30", source="door")
        self.coverage("07:00", "14:38")
        first = self.model()["notice"]
        self.assertEqual(first["time"], "12:00")
        self.assertEqual(self.model()["latest"], "10:00")
        def act(action, version):
            review(self.db, first["id"], action, self.now, settings=self.settings,
                   actor="甲", revision=version)
        act("claim", 0)
        self.coverage("14:35", "14:39")
        self.assertEqual(self.model()["notice"]["state"], "claimed")
        act("contact", 1)
        with self.assertRaises(Conflict):
            act("claim", 1)
        self.assertEqual(self.model()["notice"]["state"], "contacted")
        act("finish", 2)
        self.event("motion", "14:36", uid="more")
        self.assertIsNone(self.model()["notice"])

    def test_sos_is_independent_of_coverage_and_time_window(self):
        self.now = timestamp(local("22:15"))
        self.event("sos", "22:14", source="help")
        model = self.model()
        self.assertEqual(model["status"], "gap")
        self.assertTrue(model["notice"]["independent"])
        self.assertEqual(model["notice"]["title"], "收到主动求助")

    def test_historical_days_preserve_incomplete_and_complete_states(self):
        yesterday = date(2030, 1, 11)
        source = self.settings.sources["hall"]
        self.assertEqual(self.model(yesterday)["status"], "gap")
        ingest_coverage(self.db, source, dict(start="2030-01-11T00:00:00+08:00",
                                             end=local("00:00")), self.now)
        self.assertEqual(self.model(yesterday)["status"], "recent")
        self.assertEqual(self.model(yesterday)["updated"], "24:00")
        self.assertIsNone(self.model(yesterday)["notice"])

    def test_multiple_primary_sources_require_overlapping_coverage(self):
        sources = [item | {"primary": True} if item["id"] == "yard" else item
                   for item in DEMO["sources"]]
        self.settings = Settings.read(DEMO | {"sources": sources})
        self.coverage("07:00", "14:38")
        self.assertIsNone(self.model()["notice"])
        self.coverage("13:00", "14:37", "yard")
        self.assertIsNone(self.model()["notice"])
        self.coverage("12:37", "13:00", "yard")
        self.assertEqual(self.model()["status"], "quiet")

    def test_event_ids_are_idempotent_and_payload_changes_are_rejected(self):
        self.assertTrue(self.event("motion", "13:30"))
        self.assertFalse(self.event("motion", "13:30"))
        with self.assertRaises(ValueError):
            self.event("motion", "13:31")
        with self.assertRaises(ValueError):
            self.event("possible_fall", "13:30", uid="fall")
        with self.assertRaises(ValueError):
            self.event("motion", "15:00", uid="future")
        self.assertEqual(len(self.model()["events"]), 1)
