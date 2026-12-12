"""Household follow-up queue. Caller owns the transaction."""
from datetime import datetime
from hashlib import sha256
import json

DIRECT = {
    "sos": ("收到主动求助", "请尽快联系本人，必要时请附近的人帮忙查看。"),
    "possible_fall": ("设备报告疑似跌倒", "请联系本人或请附近的人查看，确认是否需要帮助。"),
}
ACTIONS = {"read": "已读", "claim": "我来联系", "miss": "暂未接通",
           "retry": "再次联系", "offer": "请他人接手", "take": "确认接手",
           "contact": "已联系", "finish": "已处理", "reopen": "再次跟进"}


class Conflict(ValueError):
    pass


def identifier(key):
    return sha256(json.dumps(key, separators=(",", ":")).encode()).hexdigest()[:24]


def register(db, uid, kind, stamp, source=""):
    db.execute("""INSERT OR IGNORE INTO followups (id,kind,stamp,source)
                  VALUES (?,?,?,?)""", (uid, kind, stamp, source))


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS followups (
          id TEXT PRIMARY KEY, kind TEXT NOT NULL, stamp INTEGER NOT NULL, source TEXT NOT NULL,
          state TEXT NOT NULL DEFAULT 'pending', owner TEXT NOT NULL DEFAULT '',
          revision INTEGER NOT NULL DEFAULT 0, changed INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS queue_state ON followups(state,stamp);
        CREATE TABLE IF NOT EXISTS actions (
          seq INTEGER PRIMARY KEY, id TEXT NOT NULL REFERENCES followups(id) ON DELETE CASCADE,
          actor TEXT NOT NULL, action TEXT NOT NULL, stamp INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS actions_by_id ON actions(id,seq);
    """)
    with db:
        for row in db.execute("SELECT * FROM events WHERE kind IN ('sos','possible_fall')"):
            register(db, identifier(["direct", row["source"], row["event_id"]]),
                     row["kind"], row["stamp"], row["source"])
        # Legacy records lack an owner and, for quiet suggestions, an original time.
        for row in db.execute("SELECT * FROM reviews"):
            register(db, row["id"], "legacy", row["stamp"])
            db.execute("""UPDATE followups SET state=?, changed=?, revision=1
                          WHERE id=? AND revision=0""",
                       ("legacy" if row["state"] == "contacted" else "offered",
                        row["stamp"], row["id"]))
        db.execute("DELETE FROM reviews")


def options(state, owner, actor):
    if state == "pending":
        return ["claim"]
    if state == "done":
        return ["reopen"]
    if state == "legacy":
        return ["take"]
    if owner != actor:
        return ["take"] if state in {"offered", "missed"} else []
    if state == "contacted":
        return ["finish", "retry", "offer"]
    if state == "missed":
        return ["retry", "offer", "contact"]
    if state == "offered":
        return ["retry", "contact"]
    return ["miss", "contact", "offer"]


def change(db, item, action, now, actor, revision):
    uid = item["id"]
    if not db.in_transaction:
        raise RuntimeError("需要写事务")
    if action == "read" and actor in item["readers"] and item["revision"] == revision:
        return
    if action not in item["actions"] or item["revision"] != revision:
        raise Conflict("事项已变更或无此操作")
    register(db, uid, item["kind"], item["stamp"], item.get("source", ""))
    row = db.execute("SELECT * FROM followups WHERE id=?", (uid,)).fetchone()
    if revision != row["revision"]:
        raise Conflict("请刷新")
    if action != "read":
        if action not in options(row["state"], row["owner"], actor):
            raise Conflict("当前不能执行该操作")
        state = {"claim": "claimed", "take": "claimed", "retry": "claimed",
                 "miss": "missed", "offer": "offered", "contact": "contacted",
                 "finish": "done", "reopen": "claimed"}[action]
        changed = db.execute("""UPDATE followups SET state=?,owner=?,changed=?,revision=revision+1
                             WHERE id=? AND revision=?""", (state, actor, now, uid, revision))
        if changed.rowcount != 1:
            raise Conflict("接手冲突")
    db.execute("INSERT INTO actions(id,actor,action,stamp) VALUES(?,?,?,?)",
               (uid, actor, action, now))


def queue(db, settings, now, actor, candidate):
    zone = settings.zone
    rows = db.execute("""SELECT * FROM followups WHERE stamp<=?
                      ORDER BY stamp,id""", (now,)).fetchall()
    items, done = [], []
    existing = {r["id"] for r in rows}
    if candidate and candidate["id"] not in existing:
        rows.append(candidate)
    for row in rows:
        uid, kind, state = row["id"], row["kind"], row["state"]
        active = candidate and uid == candidate["id"]
        if state == "pending" and kind == "quiet" and not active:
            continue
        events = [dict(actor=r["actor"], action=r["action"],
                       time=datetime.fromtimestamp(r["stamp"], zone).strftime("%m-%d %H:%M"))
                  for r in db.execute("SELECT * FROM actions WHERE id=? ORDER BY seq", (uid,))]
        readers = sorted({e["actor"] for e in events})
        actions = options(state, row["owner"], actor)
        if actor not in readers and state != "done":
            actions.append("read")
        when = datetime.fromtimestamp(row["stamp"], zone)
        title, detail = DIRECT.get(kind, ("问候家人", "当时记录到一段安静时间，可以打电话问候一下。"))
        if kind == "legacy":
            title, detail = "历史跟进", "旧版仅记录操作时间，联系结果未知，请核实。"
        if state == "legacy":
            detail = "旧版曾标记联系，实际结果未知，请核实。"
        item = dict(row) | dict(title=title, detail=detail, time=when.strftime("%H:%M"),
                                day=when.date().isoformat(), independent=kind in DIRECT,
                                actions=actions, readers=readers, history=events)
        (done if state == "done" else items).append(item)
    items.sort(key=lambda i: (not i["independent"], i["state"] != "pending", i["stamp"]))
    return items, sorted(done, key=lambda i: i["changed"], reverse=True)
