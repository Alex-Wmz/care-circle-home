"""Normalize a JSON event from stdin without connecting to a device."""

import argparse
import json
import sys

from . import frigate_event, imou_event


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    adapters = parser.add_subparsers(dest="adapter", required=True)
    frigate = adapters.add_parser("frigate")
    frigate.add_argument("--camera", required=True)
    imou = adapters.add_parser("imou")
    imou.add_argument("--device-id", required=True)
    imou.add_argument("--channel-id", required=True)
    args = parser.parse_args()

    max_size = 1024 * 1024
    raw = sys.stdin.buffer.read(max_size + 1)
    if len(raw) > max_size:
        parser.error("expected one JSON payload of at most 1 MiB")
    try:
        message = json.loads(raw)
    except (ValueError, RecursionError):
        parser.error("expected a valid JSON payload")

    if args.adapter == "frigate":
        event = frigate_event(message, camera=args.camera)
    else:
        event = imou_event(message, device_id=args.device_id, channel_id=args.channel_id)
    if event is not None:
        print(json.dumps(event, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
