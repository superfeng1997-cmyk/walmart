"""Local-only HTTP service. Run with python start.py, one process per data directory."""

import csv
import hashlib
import secrets
import sqlite3
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager, contextmanager
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from threading import Lock
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import ad_periods, advertising, briefing, connections, models, reports, templates
from . import db as storage
from .daily import capture, daily_sales
from .db import audit, daylist, rows, stamp, today
from .demo import create_demo
from .imports import SPECS, Invalid, apply, clean, iso, parse
from .marketplace import Marketplace, ready
from .metrics import report

WEB = Path(__file__).resolve().parent.parent / "web"
COOKIE = "harbor_session"
HOURS = 12
REPORT_DAYS = 90
gate = Lock()
attempts = defaultdict(deque)
pending = {}


@asynccontextmanager
async def lifespan(app):
    storage.init()
    try:
        yield
    finally:
        connections.clear()


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]"])


@app.middleware("http")
async def protect(req: Request, call_next):
    if req.method not in ("GET", "HEAD"):
        origin = req.headers.get("origin")
        if (
            req.headers.get("x-harbor") != "1"
            or req.headers.get("content-type", "").split(";")[0] != "application/json"
            or (origin and origin != str(req.base_url).rstrip("/"))
        ):
            return error(403, "请从本机工作台操作")
        size = req.headers.get("content-length", "")
        if not size.isdigit() or int(size) > 14 * 1024 * 1024:
            return error(413, "单次文件过大，请拆分为 10 MB 以内的报表")
    resp = await call_next(req)
    resp.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; style-src 'self' 'unsafe-inline'; form-action 'self'",
        }
    )
    return resp


def error(status, msg):
    return JSONResponse(status_code=status, content={"detail": msg})


@app.exception_handler(RequestValidationError)
async def validation(req, exc):
    return error(422, "字段缺失或格式超出限制，请检查输入")


@app.exception_handler(Invalid)
async def invalid(req, exc):
    return error(400, str(exc))


@app.exception_handler(csv.Error)
async def invalid_csv(req, exc):
    return error(400, "CSV 格式错误，请核对引号和列数")


@app.exception_handler(sqlite3.IntegrityError)
async def duplicate(req, exc):
    return error(409, "名称、账号重复或引用的数据不存在")


def database():
    with storage.connect() as db:
        yield db


DB = Depends(database)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def signed_in(db, req):
    return db.execute(
        """SELECT u.id,u.name,u.role FROM users u JOIN sessions s ON s.user=u.id
                       WHERE hash=? AND expires>? AND active=1""",
        (digest(req.cookies.get(COOKIE, "")), time.time()),
    ).fetchone()


def current(req: Request, db=DB):
    u = signed_in(db, req)
    if not u:
        raise HTTPException(401, "请重新登录")
    return dict(u)


USER = Depends(current)


def admin(u=USER):
    if u["role"] != "admin":
        raise HTTPException(403, "仅管理员可操作")
    return u


ADMIN = Depends(admin)


def check(db, u, sid, write=False):
    s = db.execute("SELECT * FROM stores WHERE id=?", (sid,)).fetchone()
    if not s or (
        u["role"] != "admin"
        and not db.execute(
            "SELECT 1 FROM access WHERE user=? AND store=?", (u["id"], sid)
        ).fetchone()
    ):
        raise HTTPException(403, "没有此店铺的权限")
    if write and u["role"] == "viewer":
        raise HTTPException(403, "只读账号无法修改")
    return dict(s)


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Body):
    name: str
    password: str = Field(max_length=256)


class Setup(Login):
    demo: bool = True
    store: str = ""


def password(p):
    if len(p.strip()) < 10:
        raise Invalid("密码至少需要 10 个字符")
    return storage.password_hash(p)


def issue(db, uid):
    token = secrets.token_urlsafe(40)
    db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
    db.execute(
        "INSERT INTO sessions VALUES(?,?,?)",
        (digest(token), uid, int(time.time()) + HOURS * 3600),
    )
    res = JSONResponse({"ok": True})
    res.set_cookie(COOKIE, token, max_age=HOURS * 3600, httponly=True, samesite="strict", path="/")
    db.commit()
    return res


@app.post("/api/setup")
def setup(b: Setup, db=DB):
    db.execute("BEGIN IMMEDIATE")
    if db.execute("SELECT 1 FROM users").fetchone():
        raise Invalid("已完成初始化，请登录")
    name = clean(b.name, 36)
    uid = db.execute(
        "INSERT INTO users(name,password,role) VALUES(?,?,'admin')",
        (name, password(b.password)),
    ).lastrowid
    if b.demo:
        create_demo(db, uid)
    else:
        sid = db.execute("INSERT INTO stores(name) VALUES(?)", (clean(b.store, 48),)).lastrowid
        audit(db, sid, name, "创建店铺")
    return issue(db, uid)


@app.post("/api/login")
def login(b: Login, req: Request, db=DB):
    key = req.client.host if req.client else "local"
    with gate:
        now = time.monotonic()
        recent = attempts[key]
        while recent and recent[0] < now - 60:
            recent.popleft()
        if len(recent) >= 10:
            raise HTTPException(429, "登录尝试过多，请稍后再试")
        recent.append(now)
    user = db.execute(
        "SELECT * FROM users WHERE name=? AND active=1", (clean(b.name, 36),)
    ).fetchone()
    if not user or not storage.verify(b.password, user["password"]):
        raise Invalid("账号或密码错误")
    with gate:
        recent.clear()
    return issue(db, user["id"])


@app.post("/api/logout")
def logout(req: Request, db=DB):
    db.execute("DELETE FROM sessions WHERE hash=?", (digest(req.cookies.get(COOKIE, "")),))
    db.commit()
    r = JSONResponse({"ok": True})
    r.delete_cookie(COOKIE)
    return r


@app.get("/api/session")
def session(req: Request, db=DB):
    u = signed_in(db, req)
    if not u:
        return {"setup": not bool(db.execute("SELECT 1 FROM users").fetchone())}
    stores = rows(
        db,
        "SELECT * FROM stores WHERE ?='admin' OR id IN (SELECT store FROM access WHERE user=?) ORDER BY id",
        u["role"],
        u["id"],
    )
    for s in stores:
        s.update(connection_status(s, u))
    return dict(
        user=dict(u),
        stores=stores,
        today=today().isoformat(),
        reportDays=REPORT_DAYS,
        ai=any(s["model"] for s in stores),
        sources=reports.SOURCES,
        adReports=reports.AD_REPORTS,
        specs=templates.specs(),
        templateArchive=templates.encoded_archive(),
    )


class NewStore(Body):
    name: str


@app.post("/api/stores")
def new_store(b: NewStore, db=DB, u=ADMIN):
    sid = db.execute("INSERT INTO stores(name) VALUES(?)", (clean(b.name, 48),)).lastrowid
    audit(db, sid, u["name"], "新增空白店铺")
    db.commit()
    return {"id": sid}


class Plan(Body):
    lead: int = Field(ge=1, le=365)
    safety: int = Field(ge=0, le=180)
    cycle: int = Field(ge=1, le=180)


@app.post("/api/{sid}/plan")
def plan(sid: int, b: Plan, db=DB, u=ADMIN):
    check(db, u, sid)
    db.execute(
        "UPDATE stores SET lead=?,safety=?,cycle=? WHERE id=?",
        (b.lead, b.safety, b.cycle, sid),
    )
    audit(
        db,
        sid,
        u["name"],
        f"更新备货参数 · 交期 {b.lead} / 安全 {b.safety} / 周期 {b.cycle} 天",
    )
    db.commit()
    return {"ok": True}


def members(db, sid):
    return rows(
        db,
        """SELECT id,name,role FROM users WHERE active=1 AND
           (role='admin' OR id IN (SELECT user FROM access WHERE store=?)) ORDER BY id""",
        sid,
    )


@app.get("/api/users")
def all_users(db=DB, u=ADMIN):
    result = rows(db, "SELECT id,name,role,active FROM users ORDER BY id")
    for a in result:
        a["stores"] = [
            r[0] for r in db.execute("SELECT store FROM access WHERE user=?", (a["id"],))
        ]
    return result


class Account(Login):
    id: int = 0
    role: str
    active: bool = True
    stores: list[int]


@app.post("/api/users")
def save_user(b: Account, db=DB, u=ADMIN):
    if b.role not in ["operator", "viewer"] or not b.stores:
        raise Invalid("请选择权限和至少一个店铺")
    name = clean(b.name, 36)
    stores = set(b.stores)
    affected = stores.copy()
    if b.id:
        uid = b.id
        if not db.execute("SELECT 1 FROM users WHERE id=? AND role!='admin'", (uid,)).fetchone():
            raise Invalid("不能修改该账号")
        affected.update(x[0] for x in db.execute("SELECT store FROM access WHERE user=?", (uid,)))
        db.execute(
            "UPDATE users SET name=?,role=?,active=? WHERE id=?",
            (name, b.role, b.active, uid),
        )
        if b.password:
            db.execute("UPDATE users SET password=? WHERE id=?", (password(b.password), uid))
        db.execute("DELETE FROM sessions WHERE user=?", (uid,))
        db.execute("DELETE FROM access WHERE user=?", (uid,))
    else:
        uid = db.execute(
            "INSERT INTO users(name,password,role,active) VALUES(?,?,?,?)",
            (name, password(b.password), b.role, b.active),
        ).lastrowid
    db.executemany("INSERT INTO access VALUES(?,?)", [(uid, s) for s in stores])
    for s in affected:
        audit(db, s, u["name"], f"维护成员权限 · {name}")
    db.commit()
    return {"ok": True}


class Change(Body):
    old: str = Field(max_length=256)
    new: str = Field(max_length=256)


@app.post("/api/password")
def change(b: Change, db=DB, u=USER):
    stored = db.execute("SELECT password FROM users WHERE id=?", (u["id"],)).fetchone()[0]
    if not storage.verify(b.old, stored):
        raise Invalid("原密码错误")
    db.execute("UPDATE users SET password=? WHERE id=?", (password(b.new), u["id"]))
    db.execute("DELETE FROM sessions WHERE user=?", (u["id"],))
    return issue(db, u["id"])


class Task(Body):
    id: int = 0
    subject: str
    sku: str = ""
    owner: int
    due: str
    state: str


@app.post("/api/{sid}/tasks")
def task(sid: int, b: Task, db=DB, u=USER):
    check(db, u, sid, True)
    if b.state not in ("open", "doing", "done") or b.owner not in [
        r["id"] for r in members(db, sid) if r["role"] != "viewer"
    ]:
        raise Invalid("请选择有效负责人和任务状态")
    if (
        b.sku
        and not db.execute(
            "SELECT 1 FROM products WHERE store=? AND sku=?", (sid, b.sku)
        ).fetchone()
    ):
        raise Invalid("该店铺不存在此 SKU")
    vals = (clean(b.subject), b.sku, b.owner, iso(b.due, True), b.state, stamp(), sid)
    if b.id:
        if not db.execute(
            "UPDATE tasks SET subject=?,sku=?,owner=?,due=?,state=?,updated=? WHERE store=? AND id=?",
            (*vals, b.id),
        ).rowcount:
            raise Invalid("任务不存在")
    else:
        db.execute(
            "INSERT INTO tasks(subject,sku,owner,due,state,updated,store) VALUES(?,?,?,?,?,?,?)",
            vals,
        )
    audit(
        db,
        sid,
        u["name"],
        f"任务 · {b.subject} · " + {"open": "待办", "doing": "跟进中", "done": "完成"}[b.state],
    )
    db.commit()
    return {"ok": True}


def span(end, days):
    stop = date.fromisoformat(iso(end)) if end else today() - timedelta(days=1)
    if not 1 <= days <= REPORT_DAYS:
        raise Invalid(f"分析周期为 1 至 {REPORT_DAYS} 天")
    if (stop - timedelta(days=days - 1)).year < 2000:
        raise Invalid("开始日期不能早于 2000-01-01")
    return stop


@app.get("/api/{sid}/report")
def get_report(sid: int, days: int = 14, end: str = "", sku: str = "", db=DB, u=USER):
    db.execute("BEGIN")
    s = check(db, u, sid)
    data = report(db, s, span(end, days), days, sku)
    if not sku:
        data["matrix"] = daily_sales(db, s)
        data.update(
            brief=briefing.read(db, sid, u["id"], data["start"], data["end"]),
            adViews=reports.views(db, sid, data["start"], data["end"]),
            adPeriods=ad_periods.summaries(db, sid),
            members=members(db, sid),
            tasks=rows(
                db,
                "SELECT * FROM tasks WHERE store=? ORDER BY state='done', due,id DESC",
                sid,
            ),
            log=rows(
                db,
                "SELECT actor,action,at FROM log WHERE store=? ORDER BY id DESC LIMIT 80",
                sid,
            ),
        )
    return data


@app.get("/api/{sid}/ad-periods/{report_id}")
def ad_period(sid: int, report_id: int, db=DB, u=USER):
    db.execute("BEGIN")
    check(db, u, sid)
    return ad_periods.read(db, sid, report_id)


@app.post("/api/{sid}/brief")
def update_brief(sid: int, b: briefing.Update, db=DB, u=USER):
    check(db, u, sid, True)
    stop = span(b.end, b.days)
    start = stop - timedelta(days=b.days - 1)
    return briefing.save(db, sid, u["id"], start.isoformat(), stop.isoformat(), b)


class Batch(Body):
    kind: str
    content: str = Field(default="", max_length=13_981_016)
    source: str = "csv"
    days: int = Field(default=7, ge=1, le=30)
    mapping: dict[str, int] | None = Field(default=None, max_length=20)
    items: dict[str, str] = Field(default_factory=dict, max_length=30)
    links_only: StrictBool = False
    analysis: StrictBool = False
    period_start: str = Field(default="", max_length=10)
    period_end: str = Field(default="", max_length=10)
    dates_unknown: StrictBool = False
    all_time: StrictBool = False
    attribution_days: Literal["", "1", "3", "7", "14", "28", "30"] = ""


def load_rows(db, sid, kind, data, source, meta=None):
    if kind == "ads":
        if meta and meta.get("period"):
            return ad_periods.save(db, sid, data, meta)
        reports.guard_ads(db, sid, data, meta)
        if meta and meta.get("analysis"):
            reports.save_breakdown(db, sid, data, meta)
            return
    if kind == "stock" and source == "api":
        current = {
            p["sku"]: p for p in rows(db, "SELECT sku,inbound,eta FROM products WHERE store=?", sid)
        }
        data = [
            dict(
                x,
                inbound=current.get(x["sku"], {}).get("inbound", 0),
                eta=current.get(x["sku"], {}).get("eta"),
            )
            for x in data
        ]
    if not meta or meta["report"] != "links":
        apply(db, sid, kind, data)
    if meta:
        reports.link_items(db, sid, meta["links"])
    if kind == "orders":
        at = stamp()
        db.executemany(
            "INSERT OR REPLACE INTO order_imports VALUES(?,?,?,?)",
            [(sid, d, at, source) for d in {r["day"] for r in data}],
        )


def revision(db, sid):
    return db.execute("SELECT max(id) FROM log WHERE store=?", (sid,)).fetchone()[0]


@app.post("/api/{sid}/preview")
def preview(sid: int, b: Batch, db=DB, u=USER):
    s = check(db, u, sid, True)
    meta = None
    source = b.source
    if u["role"] != "admin" and (b.kind in ("costs", "payouts") or b.source == "api"):
        raise HTTPException(403, "此操作仅限管理员")
    if b.source == "api":
        if s["demo"]:
            raise Invalid("请新建空白店铺连接 API")
        with exclusive(refresh_locks[sid]):
            data = Marketplace(sid).fetch(b.kind, b.days)
    elif b.source == "csv":
        if len(b.content.encode("utf-8")) > 10_485_760:
            raise Invalid("文件过大，请拆分为 10 MB 以内的报表。")
        data = parse(b.kind, b.content)
    elif b.source == "upload":
        db.execute("BEGIN")
        data, meta, review = reports.prepare(db, sid, b)
        if review:
            return {"match": review}
        source = "Walmart" if meta else "csv"
    else:
        raise Invalid("未知来源")
    skipped_sample = False
    if source == "csv":
        data, skipped_sample = templates.exclude_sample(b.kind, data)
    if not db.in_transaction:
        db.execute("BEGIN")
    rev = revision(db, sid)
    load_rows(db, sid, b.kind, data, source, meta)
    db.rollback()
    token = secrets.token_urlsafe(32)
    with gate:
        now = time.monotonic()
        for t in list(pending):
            if pending[t][0] <= now or pending[t][1:3] == (u["id"], sid):
                del pending[t]
        if len(pending) >= 12:
            raise Invalid("等待确认的预览过多，请稍后重试")
        pending[token] = (now + 300, u["id"], sid, b.kind, source, data, rev, meta)
    return {
        "token": token,
        "count": len(data),
        "sample": data[:4],
        "skipped_sample": skipped_sample,
        "kind": b.kind,
        "report": {k: v for k, v in meta.items() if k not in ("links", "slot")} if meta else None,
    }


class Confirm(Body):
    token: str


@app.post("/api/{sid}/commit")
def commit(sid: int, b: Confirm, db=DB, u=USER):
    db.execute("BEGIN IMMEDIATE")
    check(db, u, sid, True)
    with gate:
        pack = pending.get(b.token)
        if not pack or pack[1:3] != (u["id"], sid) or pack[0] <= time.monotonic():
            raise Invalid("预览失效，请重新预览")
        del pending[b.token]
    _, _, _, kind, source, data, rev, meta = pack
    if revision(db, sid) != rev:
        raise Invalid("预览后店铺数据已变动，请重新预览")
    if u["role"] != "admin" and (kind in ("costs", "payouts") or source == "api"):
        raise HTTPException(403, "权限已变更")
    report_id = load_rows(db, sid, kind, data, source, meta)
    label = meta["title"] if meta else SPECS[kind][0]
    if meta and meta["window"]:
        label += " · " + meta["window"]
    if report_id:
        label += " · " + (
            "全部时间"
            if meta["all_time"]
            else meta["start"] + " 至 " + meta["end"]
            if meta["start"]
            else "日期待核实"
        )
    audit(db, sid, u["name"], f"{source.upper()} · {label} · {len(data)} 行")
    db.commit()
    return {"count": len(data), **({"report_id": report_id} if report_id else {})}


class Coverage(Body):
    start: str
    end: str
    complete: bool


@app.post("/api/{sid}/coverage")
def coverage(sid: int, b: Coverage, db=DB, u=USER):
    check(db, u, sid, True)
    a = date.fromisoformat(iso(b.start))
    z = date.fromisoformat(iso(b.end))
    if not 0 <= (z - a).days <= 365:
        raise Invalid("日期范围应为 1 至 366 天")
    sql = (
        "INSERT OR IGNORE INTO coverage VALUES(?,?)"
        if b.complete
        else "DELETE FROM coverage WHERE store=? AND day=?"
    )
    db.executemany(sql, [(sid, d) for d in daylist(a, z)])
    audit(
        db,
        sid,
        u["name"],
        f"广告覆盖 · {a} 至 {z} · " + ("完整" if b.complete else "待核对"),
    )
    db.commit()
    return {"ok": True}


def connection_status(store, user):
    sid = store["id"]
    return dict(
        ready=not store["demo"] and ready(sid),
        **connections.public_status(sid, user["role"] == "admin", store["demo"]),
    )


refresh_locks = defaultdict(Lock)
model_locks = defaultdict(Lock)
advertising_locks = defaultdict(Lock)


@contextmanager
def exclusive(lock):
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "当前连接正在使用，请稍后再试。")
    try:
        yield
    finally:
        lock.release()


class MarketChange(Body):
    action: Literal["enable", "check", "disconnect"]
    client_id: SecretStr = SecretStr("")
    client_secret: SecretStr = SecretStr("")


@app.post("/api/{sid}/connections/marketplace")
def manage_marketplace(sid: int, b: MarketChange, db=DB, u=ADMIN):
    store = check(db, u, sid, True)
    if store["demo"]:
        raise Invalid("请先新建非模拟店铺，再连接 Marketplace。")
    with exclusive(refresh_locks[sid]):
        if b.action == "disconnect":
            connections.set_seller(sid, None)
        else:
            if b.action == "check":
                account = connections.seller(sid)
                if not account:
                    raise Invalid("尚未启用 Marketplace 连接。")
            else:
                account = connections.Seller(
                    connections.credential(b.client_id.get_secret_value()),
                    connections.credential(b.client_secret.get_secret_value()),
                )
            Marketplace(sid).test(account)
            connections.set_seller(sid, replace(account, verified=stamp()))
        return connection_status(store, u)


class AdvertisingChange(Body):
    action: Literal["enable", "check", "disconnect", "verify_advertiser"]
    advertiser_id: str = Field(default="", max_length=24)
    consumer_id: SecretStr = SecretStr("")
    token: SecretStr = SecretStr("")
    version: str = Field(default="1", max_length=8)
    private_key: SecretStr = SecretStr("")


@app.post("/api/{sid}/connections/advertising")
def manage_advertising(sid: int, b: AdvertisingChange, db=DB, u=ADMIN):
    store = check(db, u, sid, True)
    if store["demo"]:
        raise Invalid("请先新建真实店铺，再连接 Walmart Connect。")
    with exclusive(advertising_locks[sid]):
        if b.action == "disconnect":
            connections.set_advertiser(sid, None)
        else:
            if b.action == "enable":
                account = advertising.account(
                    b.advertiser_id,
                    b.consumer_id.get_secret_value(),
                    b.token.get_secret_value(),
                    b.version,
                    b.private_key.get_secret_value(),
                )
            else:
                account = connections.advertiser(sid)
                if not account:
                    raise Invalid("请先测试广告 API。")
            if b.action == "verify_advertiser":
                return {
                    "campaigns": advertising.campaign_count(account),
                    "suffix": account.advertiser_id[-4:],
                }
            connections.set_advertiser(sid, advertising.verify(account))
        return connection_status(store, u)


class ModelChange(Body):
    action: Literal["enable", "check", "disconnect"]
    provider: models.Provider = "ollama"
    name: str = Field(default="", max_length=150)
    api_key: SecretStr = SecretStr("")
    confirm_cost: StrictBool = False


@app.post("/api/{sid}/connections/model")
def manage_model(sid: int, b: ModelChange, db=DB, u=ADMIN):
    store = check(db, u, sid, True)
    with exclusive(model_locks[sid]):
        if b.action == "disconnect":
            connections.set_model(sid, None)
        else:
            if b.action == "check":
                model = connections.model(sid)
                if not model or (model.provider, model.name) != (b.provider, b.name):
                    raise Invalid("模型设置已变更，请先刷新页面。")
            else:
                key = b.api_key.get_secret_value()
                if b.provider != "ollama" and not key:
                    # Reuse only for an explicit test within this store and provider.
                    active = connections.model(sid)
                    if active and active.provider == b.provider:
                        key = active.key
                model = models.config(b.provider, b.name, key)
            if model.provider != "ollama" and not b.confirm_cost:
                raise Invalid("请先确认云端测试将发送固定测试语句，可能产生 API 费用。")
            models.generate(model, models.PROBE, test=True)
            connections.set_model(sid, replace(model, verified=stamp()))
        return connection_status(store, u)


class ListModels(Body):
    provider: models.Provider = "ollama"
    api_key: SecretStr = SecretStr("")


@app.post("/api/{sid}/connections/models")
def available_models(sid: int, b: ListModels, db=DB, u=ADMIN):
    check(db, u, sid, True)
    key = b.api_key.get_secret_value()
    if b.provider != "ollama" and not key:
        active = connections.model(sid)
        if not active or active.provider != b.provider:
            raise Invalid("请先填写对应服务商的 API Key。")
        key = active.key
    return {"models": models.names(b.provider, key)}


class DownloadModel(Body):
    name: str
    confirm_download: StrictBool


@app.post("/api/{sid}/connections/download")
def download_model(sid: int, b: DownloadModel, db=DB, u=ADMIN):
    check(db, u, sid, True)
    if not b.confirm_download or b.name not in models.DOWNLOADS:
        raise Invalid("请选择可用模型并确认下载。")
    return StreamingResponse(models.download(b.name), media_type="application/x-ndjson")


class Ask(Body):
    days: int
    end: str
    question: str = Field(max_length=300)
    provider: models.Provider = "ollama"
    name: str = ""
    confirm_cloud: StrictBool = False
    details: StrictBool = False


@app.post("/api/{sid}/ask")
def ask(sid: int, b: Ask, db=DB, u=USER):
    s = check(db, u, sid)
    with exclusive(model_locks[sid]):
        model = connections.model(sid)
        if not model:
            raise Invalid("请先在「API 与 AI 设置」启用模型。")
        if model.provider != "ollama":
            if u["role"] != "admin":
                raise HTTPException(403, "仅管理员可以调用云端模型。")
            if not b.confirm_cloud:
                raise Invalid("发送前请确认本次提问的云端数据范围。")
        expected = b.name or (model.name if b.provider == "ollama" else "")
        if (b.provider, expected) != (model.provider, model.name):
            raise Invalid("模型设置已变更，请先刷新页面。")
        question = clean(b.question, 300)
        connections.protect_text(sid, question)
        result = report(db, s, span(b.end, b.days), b.days)
        return {"answer": models.ask(model, result, question, b.details)}


@app.get("/")
def home():
    return FileResponse(WEB / "index.html")


app.mount("/web", StaticFiles(directory=WEB), name="web")


@app.get("/api/{sid}/daily")
def read_daily(sid: int, source: str = "local", db=DB, u=USER):
    db.execute("BEGIN")
    return daily_sales(db, check(db, u, sid), source)


class Refresh(Body):
    history: bool = False


@app.post("/api/{sid}/daily/refresh")
def refresh_daily(sid: int, b: Refresh, db=DB, u=ADMIN):
    store = check(db, u, sid, True)
    if store["demo"] or not ready(sid):
        raise Invalid("请先为非模拟店铺配置 Marketplace 凭据")
    with exclusive(refresh_locks[sid]):
        capture(db, sid, b.history)
        db.execute("BEGIN")
        return daily_sales(db, store, "api")
