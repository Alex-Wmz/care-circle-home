"""Offline export. Uses only the embedded fictional input, never a running instance."""
import json
from pathlib import Path

from care_circle import __version__
from .test_rehearsal import CASES, DATA, replay, snapshot


def export():
    cases = {}
    for key, definition in CASES.items():
        vm = replay(key)
        if snapshot(vm) != definition["observed"]:
            raise ValueError("Unexpected engine result: " + key)
        item = vm["notice"]
        cases[key] = {
            "as_of": definition.get("at", DATA["at"]), "selected_day": vm["day"],
            "latest": vm["latest"], "covered_until": vm["updated"], "status": vm["status"],
            "continuous": vm["continuous"], "recovering": vm["recovering"],
            "basis_from": vm["baseline"], "verified_quiet_minutes": vm["quiet_minutes"],
            "priority": item["kind"] if item else None,
            "notices": [{k: n[k] for k in ("id", "day", "time", "kind", "independent", "state")}
                        for n in vm["notices"]],
            "events": [{k: e[k] for k in ("source_id", "kind", "time")} for e in vm["events"]],
        }
    return {"schema": "care-circle.rehearsal.v1", "engine": __version__, "synthetic": True,
            "settings": DATA["settings"], "cases": cases}


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1] / "docs" / "rehearsal-results.json"
    path.write_text(json.dumps(export(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(path.name, __version__, len(CASES))
