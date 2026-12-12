import unittest

from adapters import frigate_event, imou_event


class FrigateAdapterTests(unittest.TestCase):
    camera = "sample-hall"

    def message(self, event_type="new", **override):
        return {
            "type": event_type,
            "after": {
                "id": "1768471200.5-synthetic",
                "camera": self.camera,
                "label": "person",
                "start_time": 1768471200.5,
                "false_positive": False,
                "end_time": None,
                "sub_label": "unneeded",
                "snapshot": {"box": [1, 2, 3, 4]},
                **override,
            },
        }

    def test_keeps_same_id_and_start_for_all_updates(self):
        messages = [
            self.message(),
            self.message("update", entered_zones=["hall"]),
            self.message("end", end_time=1768471260),
        ]
        event = {
            "event_id": "1768471200.5-synthetic",
            "kind": "person",
            "occurred_at": "2026-01-15T10:00:00.500000+00:00",
        }
        for message in messages:
            with self.subTest(event_type=message["type"]):
                self.assertEqual(frigate_event(message, camera=self.camera), event)

    def test_ignores_other_cameras_animals_and_unconfirmed_detections(self):
        for message in (
            self.message(camera="other-camera"),
            self.message(label="dog"),
            self.message(false_positive=True),
            self.message(false_positive=0),
            self.message(false_positive=None),
            self.message("other"),
        ):
            with self.subTest(message=message):
                self.assertIsNone(frigate_event(message, camera=self.camera))

    def test_rejects_malformed_payloads(self):
        for message in (
            None,
            [],
            {"type": "new", "after": []},
            self.message(start_time=True),
            self.message(start_time=float("inf")),
            self.message(start_time="1768471200"),
            self.message(start_time=-1.0),
            self.message(id=""),
            self.message(id="unexpected / character"),
        ):
            with self.subTest(message=message):
                self.assertIsNone(frigate_event(message, camera=self.camera))


class ImouAdapterTests(unittest.TestCase):
    source = {"device_id": "example-camera", "channel_id": "0"}

    def capability_message(self, **override):
        return {
            "msgType": "detection.person.detected",
            "deviceId": "example-camera",
            "channelId": "0",
            "alarmId": "synthetic-00",
            "time": 1768471200,
            "token": "unused",
            "thumbUrl": "https://example.invalid/unused.jpg",
            **override,
        }

    def iot_message(self, **override):
        return {
            "msgType": "iotEvent",
            "did": "example-camera",
            "channelId": "0",
            "alarmId": "synthetic-00",
            "utcTime": "20260115T100000",
            "time": "20260115180000",
            "content": {"event": "33000"},
            **override,
        }

    def test_capability_and_iot_events_normalize_same_time_and_id(self):
        expected = {
            "event_id": "synthetic-00",
            "kind": "person",
            "occurred_at": "2026-01-15T10:00:00+00:00",
        }
        self.assertEqual(imou_event(self.capability_message(), **self.source), expected)
        self.assertEqual(imou_event(self.iot_message(), **self.source), expected)

    def test_ignores_generic_motion_or_alarm_types(self):
        for message in (
            self.capability_message(msgType="videoMotion"),
            self.capability_message(msgType="offline"),
            self.capability_message(msgType="detection.unmanned.detected"),
            self.iot_message(content={"event": "32000"}),
            self.iot_message(content={"event": "312200"}),
        ):
            with self.subTest(message=message):
                self.assertIsNone(imou_event(message, **self.source))

    def test_rejects_other_channels_and_malformed_payloads(self):
        for message in (
            self.capability_message(deviceId="other-camera"),
            self.capability_message(channelId="1"),
            self.capability_message(alarmId=None),
            self.iot_message(utcTime=None),
            self.iot_message(utcTime="20260230T100000"),
            self.iot_message(content=[]),
            self.iot_message(did="other-camera"),
            "",
            None,
        ):
            with self.subTest(message=message):
                self.assertIsNone(imou_event(message, **self.source))
