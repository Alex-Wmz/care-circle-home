"""The device-neutral event and coverage model."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from statistics import median
from . import workflow
import re
import sqlite3
from zoneinfo import ZoneInfo


SOURCE_TYPES = {
    "camera": ("摄像头", {"person", "motion"}),
    "pir": ("人体传感器", {"motion"}),
    "radar": ("雷达", {"presence", "motion", "possible_fall"}),
    "contact": ("门窗传感器", {"door_open"}),
    "button": ("报平安 / 求助按钮", {"check_in", "sos"}),
    "generic": ("自定义设备", {"motion", "presence", "person", "door_open",
                            "check_in", "sos", "possible_fall"}),
}
SIGNALS = {
    "person": "人物活动", "motion": "感应到移动", "presence": "感应到有人",
    "door_open": "开门", "check_in": "主动报平安", "sos": "主动求助",
    "possible_fall": "疑似跌倒信号",
}
ACTIVITY = {"person", "motion", "presence", "check_in"}
DIRECT = workflow.DIRECT
DAY = 24 * 3600
HISTORY_DAYS = 14
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}\Z")


@dataclass(frozen=True)
class Source:
    id: str
    label: str
    zone: str
    kind: str
    primary: bool


@dataclass(frozen=True)
class Settings:
    home: str
    zone: ZoneInfo
    start: time
    end: time
    minutes: int
    freshness: int
    sources: dict[str, Source]

    @classmethod
    def read(cls, raw):
        start = time.fromisoformat(raw["observe_from"])
        end = time.fromisoformat(raw["observe_until"])
        minutes = raw["quiet_minutes"]
        freshness = raw["coverage_grace_minutes"]
        if any(t.tzinfo or t.second or t.microsecond for t in (start, end)) or start >= end:
            raise ValueError("观察时段应为同一自然日内的两个时刻")
        if type(minutes) is not int or not 30 <= minutes <= 720:
            raise ValueError("quiet_minutes 须为 30 到 720 的整数")
        if type(freshness) is not int or not 1 <= freshness <= 30:
            raise ValueError("coverage_grace_minutes 须为 1 到 30 的整数")
        sources = {}
        for item in raw["sources"]:
            source = Source(**item)
            if not valid_id(source.id) or source.id in sources or source.kind not in SOURCE_TYPES:
                raise ValueError("设备 ID 重复、格式不符或类型未知")
            if type(source.primary) is not bool:
                raise ValueError("primary 须为布尔值")
            if source.primary and (source.kind == "button" or not (SOURCE_TYPES[source.kind][1] & ACTIVITY)):
                raise ValueError("主要观察来源须能提供活动信号")
            clean_label(source.label)
            clean_label(source.zone)
            sources[source.id] = source
        if not sources or len(sources) > 32:
            raise ValueError("请配置 1 到 32 个来源")
        return cls(clean_label(raw["home"]), ZoneInfo(raw["timezone"]), start, end,
                   minutes, freshness, sources)


def clean_label(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 40:
        raise ValueError("名称须为 1 到 40 字")
    return value.strip()


def valid_id(value):
    return isinstance(value, str) and bool(ID.fullmatch(value))


def timestamp(value):
    if not isinstance(value, str) or len(value) > 40 or "T" not in value:
        raise ValueError("时间须为带时区的 ISO 8601 字符串")
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.utcoffset() is None:
        raise ValueError("时间须包含时区")
    return int(stamp.timestamp())


def connect(path):
    db = sqlite3.connect(path, timeout=5)
    db.execute("PRAGMA foreign_keys=ON")
    db.row_factory = sqlite3.Row
    return db


def init_db(db):
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS events (
            source TEXT NOT NULL, event_id TEXT NOT NULL, stamp INTEGER NOT NULL,
            kind TEXT NOT NULL, PRIMARY KEY (source, event_id)
        );
        CREATE INDEX IF NOT EXISTS event_time ON events (stamp);
        CREATE TABLE IF NOT EXISTS coverage (
            source TEXT NOT NULL, start INTEGER NOT NULL, end INTEGER NOT NULL,
            PRIMARY KEY (source, start, end)
        );
        CREATE INDEX IF NOT EXISTS coverage_end ON coverage (source, end);
        CREATE TABLE IF NOT EXISTS reviews (
            id TEXT PRIMARY KEY, state TEXT NOT NULL, stamp INTEGER NOT NULL
        );
    """)
    workflow.initialize(db)


def ingest_event(db, source, payload, now):
    if set(payload) != {"event_id", "kind", "occurred_at"}:
        raise ValueError("事件须包含 event_id、kind 和 occurred_at")
    uid, kind = payload["event_id"], payload["kind"]
    if not valid_id(uid) or not isinstance(kind, str) or kind not in SOURCE_TYPES[source.kind][1]:
        raise ValueError("事件 ID 或类型不适用于这个来源")
    stamp = timestamp(payload["occurred_at"])
    if not now - HISTORY_DAYS * DAY <= stamp <= now:
        raise ValueError("事件时间超出可接收范围")
    with db:
        inserted = db.execute("INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?)",
                              (source.id, uid, stamp, kind)).rowcount
        if kind in DIRECT:
            workflow.register(db, workflow.identifier(["direct", source.id, uid]), kind, stamp, source.id)
        if not inserted:
            prior = db.execute("SELECT stamp, kind FROM events WHERE source=? AND event_id=?",
                               (source.id, uid)).fetchone()
            if tuple(prior) != (stamp, kind):
                raise ValueError("相同事件 ID 已用于不同记录")
    return bool(inserted)


def ingest_coverage(db, source, payload, now):
    if set(payload) != {"start", "end"}:
        raise ValueError("覆盖区间须包含 start 和 end")
    start, end = timestamp(payload["start"]), timestamp(payload["end"])
    if not now - HISTORY_DAYS * DAY <= start < end <= now or end - start > 25 * 3600:
        raise ValueError("覆盖区间超出可接收范围")
    with db:
        inserted = db.execute("INSERT OR IGNORE INTO coverage VALUES (?, ?, ?)",
                              (source.id, start, end)).rowcount
    return bool(inserted)


def prune(db, cutoff):
    with db:
        db.execute("DELETE FROM events WHERE stamp < ?", (cutoff,))
        db.execute("DELETE FROM coverage WHERE end < ?", (cutoff,))
        db.execute("""DELETE FROM followups WHERE (state='done' AND changed<?)
                   OR (kind='quiet' AND state='pending' AND stamp<?)""", (cutoff, cutoff))


def intervals(db, source, start, end):
    rows = db.execute(
        "SELECT start, end FROM coverage WHERE source=? AND end>? AND start<? ORDER BY start",
        (source, start, end),
    )
    merged = []
    for row in rows:
        a, b = max(start, row["start"]), min(end, row["end"])
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


def review(db, uid, action, now, *, settings, actor, revision):
    with db:
        db.execute("BEGIN IMMEDIATE")
        vm = view(db, settings, now, datetime.fromtimestamp(now, settings.zone).date(), actor)
        item = next((i for i in vm["notices"] + vm["done"] if i["id"] == uid), None)
        if not item:
            raise workflow.Conflict("找不到待办")
        workflow.change(db, item, action, now, actor, revision)


def routine(db, settings, reference):
    """Seven completed calendar days, with every primary covered for each accepted day."""
    main = [s.id for s in settings.sources.values() if s.primary]
    samples = []
    for age in range(1, 8):
        day = reference - timedelta(days=age)
        start, end = [int(datetime.combine(d, time.min, settings.zone).timestamp())
                      for d in (day, day + timedelta(days=1))]
        if not main or any(intervals(db, key, start, end) != [(start, end)] for key in main):
            continue
        times = [datetime.fromtimestamp(r["stamp"], settings.zone)
                 for r in db.execute("SELECT * FROM events WHERE stamp>=? AND stamp<? ORDER BY stamp",
                                     (start, end)) if r["source"] in main and r["kind"] in ACTIVITY]
        if times and times[-1].timestamp() - times[0].timestamp() >= 3600:
            samples.append(dict(day=day.isoformat(), first=times[0].strftime("%H:%M"),
                                last=times[-1].strftime("%H:%M")))
    def middle(key):
        minutes = sorted(int(x[key][:2])*60 + int(x[key][3:]) for x in samples)
        mid = int(median(minutes))
        return f"{mid//60:02}:{mid%60:02}"
    enough = len(samples) >= 3
    return dict(days=7, minimum=3, count=len(samples), samples=samples,
                first=middle("first") if enough else None, last=middle("last") if enough else None)


def view(db, settings, now, day: date, actor="本机家人"):
    zone = settings.zone
    today = datetime.fromtimestamp(now, zone).date()
    historical = day < today
    start = int(datetime.combine(day, time.min, zone).timestamp())
    end_of_day = int(datetime.combine(day + timedelta(days=1), time.min, zone).timestamp())
    end = end_of_day if historical else now
    window = int(datetime.combine(day, settings.start, zone).timestamp())
    until = int(datetime.combine(day, settings.end, zone).timestamp())
    rows = db.execute("SELECT * FROM events WHERE stamp>=? AND stamp<? ORDER BY stamp DESC, source, event_id",
                      (start, end if historical else end + 1)).fetchall()
    configured = settings.sources
    rows = [row for row in rows if row["source"] in configured]
    source_display = []
    all_coverage = {key: intervals(db, key, start, end) for key in configured}
    main = [key for key, source in configured.items() if source.primary]

    def hhmm(value):
        return datetime.fromtimestamp(value, zone).strftime("%H:%M") if value is not None else None

    def freshest(reference):
        ending = [all_coverage[key][-1][1] if all_coverage[key] else None for key in reference]
        return min(ending) if ending and all(value is not None for value in ending) else None

    for key, source in configured.items():
        items = [r for r in rows if r["source"] == key]
        spans = all_coverage[key]
        sufficient = bool(spans and len(spans) == 1 and spans[0][0] == start and
                          end - spans[0][1] <= (0 if historical else settings.freshness * 60))
        source_display.append(dict(id=key, label=source.label, zone=source.zone,
                                   kind=SOURCE_TYPES[source.kind][0], type=source.kind, primary=source.primary,
                                   spans=[[a-start, b-start] for a, b in spans],
                                   ranges=[[hhmm(a), "24:00" if b == end_of_day else hhmm(b)]
                                           for a,b in spans],
                                   count=len(items), latest=hhmm(items[0]["stamp"] if items else None),
                                   complete=None if source.kind == "button" else sufficient))
    last = next((r["stamp"] for r in rows if r["kind"] in ACTIVITY and r["source"] in main), None)
    main_last = next((r["stamp"] for r in rows if r["source"] in main and
                      r["kind"] in ACTIVITY and r["stamp"] >= window), window)
    progress = freshest(main)
    baseline = None
    continuous = bool(main) and all(item["complete"] for item in source_display if item["primary"])
    status, candidate = "outside", None
    if not main:
        status = "events"
    elif historical:
        if not main or any(all_coverage[key] != [(start, end)] for key in main):
            status = "gap"
        else:
            status = "recent"
    elif window <= now < until:
        threshold = settings.minutes * 60
        if (progress is None or now - progress > settings.freshness * 60 or
                (last is not None and last > progress)):
            status = "gap"
        else:
            spans_at_progress = [next((a for a, b in reversed(all_coverage[key])
                                      if a < progress <= b), None) for key in main]
            if any(a is None for a in spans_at_progress):
                status = "gap"
            else:
                baseline = max(main_last, *spans_at_progress)
                if progress - baseline >= threshold:
                    status = "quiet"
                    uid = workflow.identifier(["quiet", day.isoformat(), sorted(main),
                                               main_last, settings.minutes])
                    candidate = dict(id=uid, kind="quiet", stamp=baseline + threshold,
                                     source="", owner="", state="pending", revision=0, changed=0)
                else:
                    status = "gap" if baseline > main_last else "recent"
    elif main and (progress is None or now - progress > settings.freshness * 60):
        status = "gap"

    if last is not None and (progress is None or last > progress):
        continuous = False
    if historical:
        live = view(db, settings, now, today, actor)
        items, done = live["notices"], live["done"]
    else:
        items, done = workflow.queue(db, settings, now, actor, candidate)
    events = [dict(source_id=row["source"], stamp=row["stamp"]-start, kind=row["kind"], time=hhmm(row["stamp"]), label=SIGNALS[row["kind"]],
                   zone=configured[row["source"]].zone, source=configured[row["source"]].label)
              for row in rows[:60]]
    return dict(home=settings.home, day=day.isoformat(), today=today.isoformat(),
                prev=(day - timedelta(days=1)).isoformat() if (today - day).days < HISTORY_DAYS - 1 else None,
                next=(day + timedelta(days=1)).isoformat() if historical else None,
                latest=hhmm(last), updated="24:00" if historical and progress == end else hhmm(progress),
                status=status, minutes=settings.minutes,
                range=f"{settings.start:%H:%M}–{settings.end:%H:%M}", sources=source_display,
                events=events, notices=items, done=done, actor=actor,
                notice=items[0] if items else None, routine=routine(db, settings, day),
                as_of=hhmm(now), continuous=continuous, elapsed=end-start,
                start_offset=window-start, stop_offset=until-start, grace=settings.freshness,
                baseline=hhmm(baseline), recovering=baseline is not None and baseline > main_last,
                quiet_minutes=((progress-baseline)//60 if baseline is not None and progress>=baseline else None),
                main_zones=list(dict.fromkeys(configured[k].zone for k in main)),
                activity_offsets=[r["stamp"]-start for r in rows if r["source"] in main and
                                  r["kind"] in ACTIVITY])
