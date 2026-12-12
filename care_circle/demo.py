"""Independent, synthetic households for the browser demo."""

from contextlib import closing
from datetime import datetime, time, timedelta

from .core import Settings, connect, init_db
from .workflow import initialize


SCENARIOS = ("normal", "quiet", "gap", "sos", "help", "resume")
DEMO = {
    "home": "演练之家",
    "timezone": "Asia/Shanghai",
    "observe_from": "07:00",
    "observe_until": "20:00",
    "quiet_minutes": 120,
    "coverage_grace_minutes": 10,
    "sources": [
        dict(id="hall", label="客厅人体传感器", zone="客厅", kind="pir", primary=True),
        dict(id="door", label="门窗传感器", zone="门口", kind="contact", primary=False),
        dict(id="yard", label="院子摄像头", zone="院子", kind="camera", primary=False),
        dict(id="help", label="报平安按钮", zone="客厅", kind="button", primary=False),
    ],
}


DEVICE_MAP = {"pir": "hall", "contact": "door", "camera": "yard", "button": "help", "radar": "radar"}


def build(root, types=None):
    config = DEMO
    if types:
        pool = DEMO["sources"] + [dict(id="radar", label="存在雷达", zone="客厅",
                                      kind="radar", primary=False)]
        sources = [s | {"primary": s["kind"] == ("pir" if "pir" in types else "camera")}
                   for s in pool if s["kind"] in types]
        config = DEMO | {"sources": sources}
    settings = Settings.read(config)
    zone = settings.zone
    today = datetime.now(zone).date()

    def stamp(date, hm):
        return int(datetime.combine(date, time.fromisoformat(hm), zone).timestamp())

    now = stamp(today, "14:40")
    paths = {}
    for scenario in SCENARIOS:
        path = paths[scenario] = root / f"{scenario}.sqlite3"
        with closing(connect(path)) as db, db:
            init_db(db)
            for age in range(8):
                day = today - timedelta(days=age)
                data = [
                    ("hall", "07:36", "motion"), ("hall", "08:18", "motion"),
                    ("door", "08:27", "door_open"), ("yard", "09:06", "person"),
                    ("hall", "10:20", "motion"),
                ]
                if not age and scenario in {"quiet", "gap", "help", "resume"}:
                    data = [entry for entry in data if entry[0] != "hall" or entry[1] == "10:20"]
                if age or scenario in {"normal", "sos"}:
                    data.extend([("hall", "11:52", "motion"), ("yard", "12:06", "person"),
                                 ("door", "13:05", "door_open"), ("hall", "14:12", "motion")])
                if age:
                    data.extend([("hall", "17:24", "motion"), ("yard", "18:12", "person"),
                                 ("hall", "20:02", "motion")])
                if age:
                    data[0] = ("hall", f"07:{20+age*3}", "motion")
                    data[-1] = ("hall", f"19:{24+age*4}", "motion")
                if "hall" not in settings.sources:
                    data = [("yard", hm, "person") if src == "hall" else (src, hm, kind)
                            for src, hm, kind in data if src != "yard"]
                data.append(("radar", "08:18", "presence"))
                if not age and scenario in {"sos", "help"}:
                    data.append(("help", "14:36", "sos"))
                for index, (source, hm, kind) in enumerate(data):
                    if source not in settings.sources:
                        continue
                    db.execute("INSERT INTO events VALUES (?, ?, ?, ?)",
                               (source, f"demo-{age}-{index}", stamp(day, hm), kind))
                for source in ("hall", "door", "yard"):
                    if source not in settings.sources:
                        continue
                    primary = settings.sources[source].primary
                    if age == 2 and primary:
                        cutoff = stamp(day, "11:30")
                    elif age:
                        cutoff = stamp(day + timedelta(days=1), "00:00")
                    elif scenario in {"gap", "help", "resume"} and primary:
                        cutoff = stamp(day, "11:12")
                    else:
                        cutoff = stamp(day, "14:35")
                    db.execute("INSERT INTO coverage VALUES (?, ?, ?)",
                               (source, stamp(day, "00:00"), cutoff))
                    if not age and scenario == "resume" and primary:
                        db.execute("INSERT INTO coverage VALUES (?, ?, ?)",
                                   (source, stamp(day, "13:00"), stamp(day, "14:35")))
            initialize(db)
    return settings, paths, now
