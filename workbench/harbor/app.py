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

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool, StrictInt
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import (
    ad_analysis,
    ad_memory,
    ad_periods,
    advertising,
    briefing,
    codex_install,
    connections,
    desktop,
    models,
    phone_network,
    reports,
    subscriptions,
    templates,
)
from . import db as storage
from .daily import capture, daily_sales
from .db import audit, daylist, rows, stamp, today
from .demo import create_demo
from .imports import SPECS, Invalid, apply, clean, iso, parse
from .marketplace import Marketplace, ready
from .metrics import report
from .phone_access import PhoneAccess

WEB = Path(__file__).resolve().parent.parent / "web"
COOKIE = "harbor_session"
HOURS = 12
REPORT_DAYS = 90
gate = Lock()
attempts = defaultdict(deque)
pending = {}
phones = PhoneAccess()


@asynccontextmanager
async def lifespan(app):
    storage.init()
    try:
        await run_in_threadpool(phones.resume)
        yield
    finally:
        await run_in_threadpool(phones.stop)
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
            "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; style-src 'self' 'unsafe-inline'; form-action 'self'",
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
        """SELECT u.id,u.name,u.role,s.expires FROM users u JOIN sessions s ON s.user=u.id
                       WHERE hash=? AND expires>? AND u.active=1 AND u.role='admin'""",
        (digest(req.cookies.get(COOKIE, "")), time.time()),
    ).fetchone()


def current(req: Request, db=DB):
    u = signed_in(db, req)
    if not u:
        raise HTTPException(401, "请重新登录")
    return dict(u, _session=digest(req.cookies[COOKIE]))


# Only the original local administrator can authenticate. Legacy accounts are retained on disk.
ADMIN = Depends(current)


def get_store(db, sid):
    s = db.execute("SELECT * FROM stores WHERE id=?", (sid,)).fetchone()
    if not s:
        raise HTTPException(403, "没有此店铺的权限")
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
        create_demo(db)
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
        "SELECT * FROM users WHERE name=? AND active=1 AND role='admin'", (clean(b.name, 36),)
    ).fetchone()
    if not user or not storage.verify(b.password, user["password"]):
        raise Invalid("账号或密码错误")
    with gate:
        recent.clear()
    return issue(db, user["id"])


@app.post("/api/logout")
def logout(req: Request, db=DB):
    owner = digest(req.cookies.get(COOKIE, ""))
    db.execute("DELETE FROM sessions WHERE hash=?", (owner,))
    db.commit()
    phones.signed_out(owner)
    subscriptions.clear(owner)
    r = JSONResponse({"ok": True})
    r.delete_cookie(COOKIE)
    return r


class Shutdown(Body):
    confirm: StrictBool


@app.post("/api/shutdown")
def shutdown(b: Shutdown, req: Request, db=DB, u=ADMIN):
    stop = getattr(req.app.state, "request_shutdown", None)
    if not callable(stop):
        raise HTTPException(409, "当前启动方式不支持从页面退出工作台")
    if not b.confirm:
        raise Invalid("请确认退出工作台")
    db.execute("DELETE FROM sessions")
    db.commit()
    phones.stop()
    # Ask our own launcher to exit only once the response has been sent. Uvicorn
    # drains active requests before lifespan cleanup releases temporary connections.
    res = JSONResponse({"ok": True}, background=BackgroundTask(stop))
    res.delete_cookie(COOKIE)
    return res


@app.get("/api/session")
def session(req: Request, db=DB):
    u = signed_in(db, req)
    if not u:
        return {"setup": not bool(db.execute("SELECT 1 FROM users").fetchone())}
    stores = rows(db, "SELECT * FROM stores ORDER BY id")
    actor = dict(u, _session=digest(req.cookies[COOKIE]))
    for s in stores:
        s.update(connection_status(s, actor))
    return dict(
        user={k: u[k] for k in ("id", "name", "role")},
        canShutdown=callable(getattr(req.app.state, "request_shutdown", None)),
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
    get_store(db, sid)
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


class Change(Body):
    old: str = Field(max_length=256)
    new: str = Field(max_length=256)


@app.post("/api/password")
def change(b: Change, db=DB, u=ADMIN):
    stored = db.execute("SELECT password FROM users WHERE id=?", (u["id"],)).fetchone()[0]
    if not storage.verify(b.old, stored):
        raise Invalid("原密码错误")
    db.execute("UPDATE users SET password=? WHERE id=?", (password(b.new), u["id"]))
    db.execute("DELETE FROM sessions WHERE user=?", (u["id"],))
    db.execute("DELETE FROM phone_devices WHERE user=?", (u["id"],))
    db.execute("DELETE FROM phone_startup WHERE user=?", (u["id"],))
    subscriptions.clear()
    response = issue(db, u["id"])
    phones.stop()
    return response


class PhoneEnable(Body):
    remember: StrictBool = False


class PhoneIssue(Body):
    label: str = Field(min_length=1, max_length=32)
    stores: list[StrictInt] = Field(min_length=1, max_length=100)


class PhoneTicket(Body):
    ticket: str = Field(pattern=r"^[0-9a-f]{20}$")


class PhoneDevice(Body):
    device: str = Field(pattern=r"^[0-9a-f]{24}$")


class PhoneAI(PhoneDevice):
    store: StrictInt
    allow: StrictBool
    confirm: StrictBool = False
    provider: str = Field(default="", max_length=12)
    name: str = Field(default="", max_length=150)
    binding: str = Field(default="", max_length=32)


@app.get("/api/phone/status")
def phone_status(db=DB, u=ADMIN):
    return phones.status(db, u["id"])


@app.post("/api/phone/check")
def check_phone(b: Body, u=ADMIN):
    return {"url": phone_network.inspect().url}


@app.post("/api/phone/enable")
def enable_phone(b: PhoneEnable, db=DB, u=ADMIN):
    phones.enable(db, u, b.remember)
    return phones.status(db, u["id"])


@app.post("/api/phone/stop")
def stop_phone(b: Body, db=DB, u=ADMIN):
    phones.stop(db)
    return phones.status(db, u["id"])


@app.post("/api/phone/issue")
def issue_phone(b: PhoneIssue, db=DB, u=ADMIN):
    return phones.issue(db, u, b.label, b.stores)


@app.post("/api/phone/cancel")
def cancel_phone(b: PhoneTicket, u=ADMIN):
    phones.cancel(b.ticket)
    return {"ok": True}


@app.post("/api/phone/revoke")
def revoke_phone(b: PhoneDevice, db=DB, u=ADMIN):
    phones.revoke(db, b.device, u["id"])
    return phones.status(db, u["id"])


@app.post("/api/phone/ai")
def phone_ai(b: PhoneAI, db=DB, u=ADMIN):
    phones.allow_ai(db, u, b)
    return phones.status(db, u["id"])


def span(end, days):
    stop = date.fromisoformat(iso(end)) if end else today() - timedelta(days=1)
    if not 1 <= days <= REPORT_DAYS:
        raise Invalid(f"分析周期为 1 至 {REPORT_DAYS} 天")
    if (stop - timedelta(days=days - 1)).year < 2000:
        raise Invalid("开始日期不能早于 2000-01-01")
    return stop


@app.get("/api/{sid}/report")
def get_report(sid: int, days: int = 14, end: str = "", sku: str = "", db=DB, u=ADMIN):
    db.execute("BEGIN")
    s = get_store(db, sid)
    data = report(db, s, span(end, days), days, sku)
    if not sku:
        data["matrix"] = daily_sales(db, s)
        data.update(
            brief=briefing.read(db, sid, u["id"], data["start"], data["end"]),
            adRevision=revision(db, sid) or 0,
            adGoals=ad_analysis.goals(db, sid),
            adMemory=ad_memory.read(db, sid, u["id"]),
            adLedgers=ad_analysis.ledger_sources(db, sid, data["start"], data["end"]),
            adViews=reports.views(db, sid, data["start"], data["end"]),
            adPeriods=ad_periods.summaries(db, sid),
            log=rows(
                db,
                """SELECT actor,action,at FROM log WHERE store=?
                AND action NOT LIKE '任务 · %' AND action NOT LIKE '维护成员权限 · %'
                ORDER BY id DESC LIMIT 80""",
                sid,
            ),
        )
    return data


@app.get("/api/{sid}/ad-periods/{report_id}")
def ad_period(sid: int, report_id: int, db=DB, u=ADMIN):
    db.execute("BEGIN")
    get_store(db, sid)
    return ad_periods.read(db, sid, report_id)


@app.post("/api/{sid}/brief")
def update_brief(sid: int, b: briefing.Update, db=DB, u=ADMIN):
    get_store(db, sid)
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
def preview(sid: int, b: Batch, db=DB, u=ADMIN):
    s = get_store(db, sid)
    meta = None
    source = b.source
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
def commit(sid: int, b: Confirm, db=DB, u=ADMIN):
    db.execute("BEGIN IMMEDIATE")
    get_store(db, sid)
    with gate:
        pack = pending.get(b.token)
        if not pack or pack[1:3] != (u["id"], sid) or pack[0] <= time.monotonic():
            raise Invalid("预览失效，请重新预览")
        del pending[b.token]
    _, _, _, kind, source, data, rev, meta = pack
    if revision(db, sid) != rev:
        raise Invalid("预览后店铺数据已变动，请重新预览")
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
def coverage(sid: int, b: Coverage, db=DB, u=ADMIN):
    get_store(db, sid)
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
        **connections.public_status(sid, user["role"] == "admin", store["demo"], user["_session"]),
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
    store = get_store(db, sid)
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
        if b.action != "check":
            phones.seller_changed(sid)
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
    store = get_store(db, sid)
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


class CodexAction(Body):
    action: Literal["status", "login", "cancel", "refresh"]
    binding: str = Field(default="", max_length=32)


@app.post("/api/{sid}/connections/codex")
def manage_subscription(sid: int, b: CodexAction, db=DB, u=ADMIN):
    get_store(db, sid)
    owner = u["_session"]
    with exclusive(model_locks[sid]):
        if b.action == "login":
            subscriptions.start(sid, owner, u["expires"])
            if not db.execute(
                "SELECT 1 FROM sessions WHERE hash=? AND expires>?", (owner, time.time())
            ).fetchone():
                subscriptions.release(sid, owner)
                raise HTTPException(401, "请重新登录")
        elif b.action == "cancel":
            subscriptions.require(sid, owner, b.binding)
            current_model = connections.model(sid)
            if current_model and current_model.binding == b.binding:
                raise Invalid("请在当前模型中点击停用以结束登录。")
            subscriptions.release(sid, owner)
        elif b.action == "refresh":
            subscriptions.require(sid, owner, b.binding)
        return subscriptions.status(sid, owner, refresh=b.action == "refresh")


@app.get("/api/{sid}/connections/codex/authorize")
def authorize_subscription(sid: int, binding: str, db=DB, u=ADMIN):
    get_store(db, sid)
    with exclusive(model_locks[sid]):
        return RedirectResponse(
            subscriptions.login_url(sid, u["_session"], binding), status_code=303
        )


class InstallCodex(Body):
    confirm_download: StrictBool


@app.post("/api/{sid}/connections/codex/install")
def install_subscription(sid: int, b: InstallCodex, db=DB, u=ADMIN):
    get_store(db, sid)
    if not b.confirm_download:
        raise Invalid("请先确认下载官方 Codex 组件。")
    return StreamingResponse(codex_install.install(), media_type="application/x-ndjson")


class ModelChange(Body):
    action: Literal["enable", "check", "disconnect"]
    provider: models.Provider = "ollama"
    name: str = Field(default="", max_length=150)
    api_key: SecretStr = SecretStr("")
    confirm_cost: StrictBool = False
    binding: str = Field(default="", max_length=32)


@app.post("/api/{sid}/connections/model")
def manage_model(sid: int, b: ModelChange, db=DB, u=ADMIN):
    store = get_store(db, sid)
    owner = u["_session"]
    with exclusive(model_locks[sid]):
        if b.provider == "codex" and b.api_key.get_secret_value():
            raise Invalid("ChatGPT 订阅登录不接收 API Key。")
        if b.action == "disconnect":
            active = connections.model(sid)
            if active and active.provider == "codex" and b.binding != active.binding:
                raise Invalid("模型设置已变更，请先刷新页面。")
            subscriptions.release(sid, owner)
            connections.set_model(sid, None)
        else:
            if b.action == "check":
                model = connections.model(sid)
                if not model or (model.provider, model.name) != (b.provider, b.name):
                    raise Invalid("模型设置已变更，请先刷新页面。")
                if b.provider == "codex":
                    if model.binding != b.binding:
                        raise Invalid("ChatGPT 连接已变更，请刷新页面。")
                    subscriptions.require(sid, owner, b.binding)
            elif b.provider == "codex":
                model = subscriptions.choose(sid, owner, b.binding, b.name)
            else:
                key = b.api_key.get_secret_value()
                if b.provider != "ollama" and not key:
                    # Reuse only for an explicit test within this store and provider.
                    active = connections.model(sid)
                    if active and active.provider == b.provider:
                        key = active.key
                model = models.config(b.provider, b.name, key)
            if model.provider != "ollama" and not b.confirm_cost:
                if model.provider == "codex":
                    raise Invalid("请先确认向 Codex 发送固定测试语句并使用套餐用量。")
                raise Invalid("请先确认云端测试将发送固定测试语句，可能产生 API 费用。")
            models.generate(model, models.PROBE, test=True)
            if model.provider == "codex":
                subscriptions.activate(sid, owner, model.binding)
            elif b.action == "enable":
                subscriptions.release(sid, owner)
            connections.set_model(sid, replace(model, verified=stamp()))
        if b.action != "check":
            phones.model_changed(sid)
        return connection_status(store, u)


class ListModels(Body):
    provider: models.Provider = "ollama"
    api_key: SecretStr = SecretStr("")


@app.post("/api/{sid}/connections/models")
def available_models(sid: int, b: ListModels, db=DB, u=ADMIN):
    get_store(db, sid)
    key = b.api_key.get_secret_value()
    if b.provider == "codex":
        raise Invalid("请从 ChatGPT 订阅入口登录并读取模型。")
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
    get_store(db, sid)
    if not b.confirm_download or b.name not in models.DOWNLOADS:
        raise Invalid("请选择可用模型并确认下载。")
    return StreamingResponse(models.download(b.name), media_type="application/x-ndjson")


class Ask(Body):
    days: int
    end: str
    question: str = Field(max_length=300)
    provider: models.Provider = "ollama"
    binding: str = Field(default="", max_length=32)
    name: str = ""
    confirm_cloud: StrictBool = False
    details: StrictBool = False


@app.post("/api/{sid}/ask")
def ask(sid: int, b: Ask, db=DB, u=ADMIN):
    s = get_store(db, sid)
    with exclusive(model_locks[sid]):
        model = connections.model(sid)
        if not model:
            raise Invalid("请先在「API 与 AI 设置」启用模型。")
        if model.provider != "ollama" and not b.confirm_cloud:
            raise Invalid("发送前请确认本次提问的云端数据范围。")
        expected = b.name or (model.name if b.provider == "ollama" else "")
        if (b.provider, expected, b.binding) != (model.provider, model.name, model.binding):
            raise Invalid("模型设置已变更，请先刷新页面。")
        if model.provider == "codex":
            subscriptions.require(sid, u["_session"], b.binding)
        question = clean(b.question, 300)
        connections.protect_text(sid, question)
        result = report(db, s, span(b.end, b.days), b.days)
        return {"answer": models.ask(model, result, question, b.details)}


@app.post("/api/{sid}/ad-goals")
def set_ad_goals(sid: int, b: ad_analysis.Goals, db=DB, u=ADMIN):
    db.execute("BEGIN IMMEDIATE")
    get_store(db, sid)
    db.execute(
        """INSERT INTO ad_goals VALUES(?,?,?) ON CONFLICT(store) DO UPDATE SET
        target_bp=excluded.target_bp,min_clicks=excluded.min_clicks""",
        (sid, b.target_bp, b.min_clicks),
    )
    audit(db, sid, u["name"], f"广告分析目标 · ACOS {b.target_bp / 100:g}% · {b.min_clicks} 次点击")
    db.commit()
    return {"ok": True}


@app.post("/api/{sid}/ad-memory")
def change_ad_memory(sid: int, b: ad_memory.Change, db=DB, u=ADMIN):
    get_store(db, sid)
    with exclusive(model_locks[sid]):
        db.execute("BEGIN IMMEDIATE")
        saved = ad_memory.change(db, sid, u["id"], b)
        # Keep rule text out of the activity log. Changes to personal preferences
        # do not advance the shop's advertising data revision or discard a chat.
        db.commit()
        return saved


@app.post("/api/{sid}/ad-analysis")
def analyze_ads(sid: int, b: ad_analysis.Request, req: Request, db=DB, u=ADMIN):
    get_store(db, sid)
    with exclusive(model_locks[sid]):
        db.execute("BEGIN")
        model = connections.model(sid)
        if not model or (b.provider, b.name, b.binding) != (
            model.provider,
            model.name,
            model.binding,
        ):
            raise Invalid("请先在「API 与 AI 设置」连接模型，或刷新已变更的设置。")
        if model.provider != "ollama" and not b.confirm_cloud:
            if model.provider == "codex":
                raise Invalid("请确认本次广告分析的数据范围和 Codex 用量。")
            raise Invalid("请确认本次广告分析的数据范围和云端费用。")
        session_hash = digest(req.cookies[COOKIE])
        if model.provider == "codex":
            subscriptions.require(sid, session_hash, b.binding)
        ad_analysis.validate_conversation(sid, session_hash, model, b)
        if b.revision != (revision(db, sid) or 0) or ad_analysis.goals(db, sid) != {
            "target_bp": b.target_bp,
            "min_clicks": b.min_clicks,
        }:
            raise Invalid(ad_analysis.STALE)
        stop = span(b.end, b.days)
        start = stop - timedelta(days=b.days - 1)
        memories = ad_memory.for_analysis(db, sid, u["id"], b)
        prompt = ad_analysis.build_prompt(db, sid, start.isoformat(), stop.isoformat(), b, memories)
        # Never hold a read transaction while waiting on the model.
        db.rollback()
        answer = models.generate(model, prompt)
        connections.protect_text(sid, answer)
        return {
            "answer": answer,
            "conversation": ad_analysis.continue_conversation(sid, session_hash, model, b, answer),
        }


@app.head("/")
def desktop_probe():
    return Response(
        status_code=204,
        headers={
            "X-Harbor-Instance": desktop.instance_id(),
            "X-Harbor-Launcher": desktop.SHORTCUT_VERSION,
        },
    )


@app.get("/")
def home():
    return FileResponse(WEB / "index.html")


app.mount("/web", StaticFiles(directory=WEB), name="web")


@app.get("/api/{sid}/daily")
def read_daily(sid: int, source: str = "local", db=DB, u=ADMIN):
    db.execute("BEGIN")
    return daily_sales(db, get_store(db, sid), source)


class Refresh(Body):
    history: bool = False


@app.post("/api/{sid}/daily/refresh")
def refresh_daily(sid: int, b: Refresh, db=DB, u=ADMIN):
    store = get_store(db, sid)
    if store["demo"] or not ready(sid):
        raise Invalid("请先为非模拟店铺配置 Marketplace 凭据")
    with exclusive(refresh_locks[sid]):
        capture(db, sid, b.history)
        db.execute("BEGIN")
        return daily_sales(db, store, "api")
