"""Run a loopback-only preview or local integration sandbox."""

import argparse
import base64
from threading import Lock
from contextlib import closing
from datetime import date, datetime
from functools import partial
import hmac
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import time
from urllib.parse import parse_qs, urlsplit

from .core import (DAY, HISTORY_DAYS, Settings, connect, ingest_coverage, ingest_event,
                   init_db, prune, review, view)
from .demo import build, DEVICE_MAP
from .workflow import Conflict
from .views import render


STYLE = Path(__file__).with_name("static") / "style.css"
API_PREFIX = "/api/v1/sources/"


DEFAULT_PLAN = "pir,contact,button"


class Plans:
    def __init__(self, settings, paths, fixed):
        self.initial = (settings, paths, fixed)
        self.cache = {}
        self.lock = Lock()

    def get(self, plan):
        if not plan:
            return self.initial
        items = set(plan.split(","))
        if self.initial[2] is None or not items <= DEVICE_MAP.keys():
            raise ValueError("设备组合无效")
        key = ",".join(sorted(items))
        with self.lock:
            if key not in self.cache:
                root = Path(self.initial[1]["normal"]).parent / ("plan-" + str(len(self.cache)))
                root.mkdir()
                self.cache[key] = build(root, items)
            return self.cache[key]


def members(raw):
    accounts = json.loads(raw)
    if not isinstance(accounts, dict) or len(accounts)>20:
        raise ValueError("本机成员配置无效")
    for name, secret in accounts.items():
        if (not name.isascii() or not name.isalnum() or len(name)>24 or not isinstance(secret, str)
                or not secret.isascii() or not secret.isprintable() or len(secret)<20):
            raise ValueError("本机成员须用简短英文数字代号和至少 20 位 ASCII 口令")
    return accounts


class Handler(BaseHTTPRequestHandler):
    server_version = "CareCircle"
    sys_version = ""

    def __init__(self, *args, plans, accounts, token, csrf, **kwargs):
        self.plans = plans
        self.accounts = accounts
        self.settings, self.paths, self.fixed_now = plans.initial
        self.token = token
        self.csrf = csrf
        self.demo = self.fixed_now is not None
        super().__init__(*args, **kwargs)

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def log_message(self, *_args):
        pass

    def send(self, status, text, content_type="text/plain; charset=utf-8", location=None):
        body = text if isinstance(text, bytes) else text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'self'; img-src 'self'; "
                         "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
        if status == 401 and self.accounts and not self.path.startswith(API_PREFIX):
            self.send_header("WWW-Authenticate", 'Basic realm="Care Circle"')
        if location:
            self.send_header("Location", location)
        self.end_headers()
        self.wfile.write(body)

    def valid_host(self):
        port = self.server.server_port
        host = self.headers.get("Host", "")
        return host in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def now(self):
        return self.fixed_now if self.demo else int(time.time())

    def identity(self):
        self.actor = "本机家人"
        if self.demo or not self.accounts:
            return True
        try:
            scheme, data = self.headers.get("Authorization", "").split(" ", 1)
            name, password = base64.b64decode(data, validate=True).decode("ascii").split(":", 1)
            if scheme.lower() != "basic" or name not in self.accounts or not hmac.compare_digest(
                    self.accounts[name], password):
                return False
            self.actor = name
            return True
        except (ValueError, UnicodeError):
            return False

    def select(self, fields):
        self.plan = fields.get("plan", [DEFAULT_PLAN])[0] if self.demo else ""
        self.settings, self.paths, self.fixed_now = self.plans.get(self.plan)
        if self.demo:
            self.actor = fields.get("actor", ["家人甲"])[0]
            if self.actor not in ("家人甲", "家人乙"):
                raise ValueError("角色无效")
        self.scenario = fields.get("scenario", ["quiet"])[0] if self.demo else "normal"
        if self.scenario not in self.paths:
            raise ValueError("场景无效")
        if self.scenario in {"help", "sos"} and "help" not in self.settings.sources:
            raise ValueError("求助演练需添加独立按钮")
        today = datetime.fromtimestamp(self.now(), self.settings.zone).date()
        self.day = date.fromisoformat(fields.get("day", [today.isoformat()])[0])
        if not 0 <= (today - self.day).days < HISTORY_DAYS:
            raise ValueError("日期无效")
        context = "|".join([self.actor, self.plan, self.scenario]).encode()
        self.nonce = hmac.digest(self.csrf.encode(), context, "sha256").hex()

    def dashboard(self, db):
        model = view(db, self.settings, self.now(), self.day, self.actor)
        return model | dict(demo=self.demo, scenario=self.scenario, csrf=self.nonce, plan=self.plan)

    def do_GET(self):
        if not self.valid_host():
            return self.send(HTTPStatus.FORBIDDEN, "请使用本机预览地址。")
        url = urlsplit(self.path)
        if url.path == "/room.webp":
            return self.send(HTTPStatus.OK, STYLE.with_name("room.webp").read_bytes(), "image/webp")
        if url.path == "/style.css":
            return self.send(HTTPStatus.OK, STYLE.read_text(encoding="utf-8"),
                             "text/css; charset=utf-8")
        if url.path != "/":
            return self.send(HTTPStatus.NOT_FOUND, "找不到这个页面。")
        if not self.identity():
            return self.send(401, "请输入本机家庭成员凭据。")
        try:
            query = parse_qs(url.query, max_num_fields=12)
            if self.demo and "custom" in query and not query.get("device"):
                raise ValueError("请至少选一件设备")
            if self.demo and "device" in query:
                query["plan"] = [",".join(sorted(set(query["device"])))]
            self.select(query)
        except ValueError:
            return self.send(400, "请返回并选择有效日期和至少一件设备。求助演练需要独立按钮。")
        with closing(connect(self.paths[self.scenario])) as db, db:
            db.execute("BEGIN")
            model = self.dashboard(db)
        self.send(HTTPStatus.OK, render(model), "text/html; charset=utf-8")

    def read_body(self, expected):
        if self.headers.get_content_type() != expected:
            raise ValueError("请求类型不符")
        size = int(self.headers.get("Content-Length", "0"))
        if not 1 <= size <= 4096:
            raise ValueError("请求过大或为空")
        return self.rfile.read(size).decode("utf-8")

    def receive(self, path):
        bearer = self.headers.get("Authorization", "").encode()
        if self.demo or not self.token:
            return self.send(HTTPStatus.NOT_FOUND, "当前未开启本机设备入口。")
        if not hmac.compare_digest(bearer, f"Bearer {self.token}".encode()):
            return self.send(HTTPStatus.UNAUTHORIZED, "设备授权不符。")
        parts = path.removeprefix(API_PREFIX).split("/")
        if len(parts) != 2 or parts[0] not in self.settings.sources:
            return self.send(HTTPStatus.NOT_FOUND, "找不到这个设备。")
        receive = {"events": ingest_event, "coverage": ingest_coverage}.get(parts[1])
        if receive is None:
            return self.send(HTTPStatus.NOT_FOUND, "找不到这个接口。")
        try:
            body = json.loads(self.read_body("application/json"))
            if not isinstance(body, dict):
                raise ValueError("请求须为 JSON 对象")
            now = self.now()
            with closing(connect(self.paths["normal"])) as db:
                inserted = receive(db, self.settings.sources[parts[0]], body, now)
                prune(db, now - HISTORY_DAYS * DAY)
        except (ValueError, OverflowError, OSError):
            return self.send(HTTPStatus.BAD_REQUEST, "请检查字段、设备类型和时间范围。")
        self.send(HTTPStatus.CREATED if inserted else HTTPStatus.OK,
                  json.dumps({"inserted": inserted}), "application/json")

    def do_POST(self):
        if not self.valid_host():
            return self.send(HTTPStatus.FORBIDDEN, "请使用本机预览地址。")
        path = urlsplit(self.path).path
        if path.startswith(API_PREFIX):
            return self.receive(path)
        if path != "/review":
            return self.send(HTTPStatus.NOT_FOUND, "找不到这个页面。")
        if not self.identity():
            return self.send(401, "请登录。")
        try:
            form = parse_qs(self.read_body("application/x-www-form-urlencoded"), max_num_fields=10)
            self.select(form)
            if not hmac.compare_digest(self.nonce.encode(), form["csrf"][0].encode()):
                raise ValueError("验证失败")
            version = int(form["revision"][0])
            if not 0 <= version < 2**63:
                raise ValueError("版本无效")
            with closing(connect(self.paths[self.scenario])) as db:
                review(db, form["id"][0], form["action"][0], self.now(), settings=self.settings,
                       actor=self.actor, revision=version)
        except Conflict:
            return self.send(409, "已有家人更新了进展，请返回并刷新。")
        except (KeyError, ValueError, OSError):
            return self.send(400, "这条操作无效，请返回并刷新。")
        location = f"/?day={self.day.isoformat()}"
        if self.demo:
            from urllib.parse import urlencode
            location += "&" + urlencode(dict(scenario=self.scenario, actor=self.actor, plan=self.plan))
        self.send(HTTPStatus.SEE_OTHER, "已保存", location=location)


def run(settings, paths, fixed_now, token, port, accounts=None):
    handler = partial(Handler, plans=Plans(settings, paths, fixed_now), accounts=accounts,
                      token=token, csrf=secrets.token_urlsafe(24))
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
        print(f"相伴在家 · http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--db", type=Path)
    parser.add_argument("--port", type=int, default=8790)
    args = parser.parse_args()
    if args.demo:
        if args.config or args.db:
            parser.error("演示模式使用独立的临时库")
        with TemporaryDirectory(prefix="care-circle-") as directory:
            settings, paths, now = build(Path(directory))
            run(settings, paths, now, None, args.port)
        return
    if args.config is None or args.db is None:
        parser.error("请指定 --demo，或同时指定 --config 和 --db")
    try:
        settings = Settings.read(json.loads(args.config.read_text(encoding="utf-8")))
        accounts = members(os.environ.get("CARE_CIRCLE_MEMBERS", "{}"))
        token = os.environ.get("CARE_CIRCLE_INGEST_TOKEN")
        if token and (len(token) < 32 or not token.isascii() or not token.isprintable() or
                      any(char.isspace() for char in token)):
            raise ValueError("设备入口密钥须为 32 位及以上的可打印 ASCII 字符，且不能含空格")
        with closing(connect(args.db)) as db:
            init_db(db)
            prune(db, int(time.time()) - HISTORY_DAYS * DAY)
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.error(f"无法读取本机配置或数据库：{error}")
    run(settings, {"normal": args.db}, None, token, args.port, accounts)


if __name__ == "__main__":
    main()
