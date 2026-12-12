"""Convert selected vendor event payloads to Care Circle events."""

from collections.abc import Mapping
from datetime import datetime, timezone
import re
from typing import TypedDict


class PersonEvent(TypedDict):
    event_id: str
    kind: str
    occurred_at: str


def _event_id(value: object) -> str | None:
    if type(value) is int and value >= 0:
        value = str(value)
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}", value):
        return value
    return None


def _epoch(value: object) -> datetime | None:
    if type(value) not in (int, float):
        return None
    try:
        if value > 0:
            return datetime.fromtimestamp(value, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return None


def _person_event(event_id: object, occurred_at: datetime | None) -> PersonEvent | None:
    normalized_id = _event_id(event_id)
    if normalized_id is None or occurred_at is None:
        return None
    return {
        "event_id": normalized_id,
        "kind": "person",
        "occurred_at": occurred_at.isoformat(),
    }


def frigate_event(message: object, *, camera: str) -> PersonEvent | None:
    """Read one frigate/events MQTT payload for the configured camera."""
    if not isinstance(message, Mapping) or message.get("type") not in ("new", "update", "end"):
        return None
    after = message.get("after")
    if not isinstance(after, Mapping):
        return None
    if after.get("camera") != camera or after.get("label") != "person":
        return None
    if after.get("false_positive") is not False:
        return None
    return _person_event(after.get("id"), _epoch(after.get("start_time")))


def imou_event(message: object, *, device_id: str, channel_id: str) -> PersonEvent | None:
    """Read an Imou capability event or IoT person event for one channel."""
    if not isinstance(message, Mapping) or message.get("channelId") != channel_id:
        return None
    message_type = message.get("msgType")
    if message_type == "detection.person.detected" and message.get("deviceId") == device_id:
        return _person_event(message.get("alarmId"), _epoch(message.get("time")))
    if message_type != "iotEvent" or message.get("did") != device_id:
        return None
    content = message.get("content")
    utc_time = message.get("utcTime")
    if not isinstance(content, Mapping) or content.get("event") != "33000":
        return None
    if not isinstance(utc_time, str) or not re.fullmatch(r"[0-9]{8}T[0-9]{6}", utc_time):
        return None
    try:
        occurred_at = datetime.strptime(utc_time, "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return _person_event(message.get("alarmId"), occurred_at)
