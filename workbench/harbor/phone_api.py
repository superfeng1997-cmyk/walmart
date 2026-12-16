"""Phone-only HTTPS origin. Never mount or proxy the desktop ASGI app here."""

from email.header import decode_header, make_header
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import Field, StrictBool

from . import ad_analysis, ad_memory, ad_periods, db, phone_data
from .db import today
from .imports import Invalid
from .marketplace import ready
from .phone_access import DEVICE_SECONDS
from .phone_data import Body, Chat, fields

COOKIE = "__Host-harbor-phone"
ROOT = Path(__file__).resolve().parents[1]
PHONE = ROOT / "phone"
FILES = {
    "": PHONE / "index.html",
    "phone.css": PHONE / "phone.css",
    "phone.js": PHONE / "phone.js",
    "screen.js": PHONE / "screen.js",
    "manifest.webmanifest": PHONE / "manifest.webmanifest",
    "icon-192.png": PHONE / "icon-192.png",
    "icon-512.png": PHONE / "icon-512.png",
    "apple-touch-icon.png": PHONE / "apple-touch-icon.png",
    "mark.svg": ROOT / "web/mark.svg",
    "art.js": ROOT / "web/art.js",
    "ad-metrics.js": ROOT / "web/ad-metrics.js",
}


class Pair(Body):
    code: str = Field(pattern=r"^([0-9]{8}|[a-zA-Z0-9_-]{43})$")


class Refresh(Body):
    history: StrictBool = False


def _from_owner(req, net):
    h = req.headers
    if not req.client or req.client.host != "127.0.0.1":
        return False
    if (
        h.getlist("host") != [net.authority]
        or h.getlist("x-forwarded-proto") != ["https"]
        or "tailscale-funnel-request" in h
        or len(h.getlist("tailscale-user-login")) != 1
    ):
        return False
    try:
        login = str(make_header(decode_header(h["tailscale-user-login"])))
    except (UnicodeError, ValueError, LookupError):
        return False
    return login.casefold() == net.login


def _read():
    with db.connect() as conn:
        conn.execute("PRAGMA query_only=ON")
        yield conn


def phone_app(access, gateway):
    from .app import exclusive, model_locks, refresh_locks, revision, span

    phone = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)
    net = gateway.network

    def reject(status, message):
        return JSONResponse(
            {"detail": message}, status_code=status, headers={"Cache-Control": "no-store"}
        )

    @phone.middleware("http")
    async def protect(req: Request, call_next):
        if gateway is not access.gateway or not gateway.alive() or not _from_owner(req, net):
            return reject(403, "请在手机开启 Tailscale，使用与电脑相同的个人账号。")
        h = req.headers
        if req.method == "POST":
            if (
                h.getlist("origin") != [net.url]
                or h.getlist("x-harbor-phone") != ["1"]
                or h.get("content-type", "").split(";")[0].strip() != "application/json"
            ):
                return reject(403, "请从已绑定的手机页面操作。")
            size = h.get("content-length", "")
            if not size.isdigit() or len(size) > 7 or int(size) > 192 * 1024:
                return reject(413, "请求过大，请开始新对话。")
        elif req.method not in ("GET", "HEAD"):
            return reject(405, "手机端仅提供查看。")
        resp = await call_next(req)
        resp.headers.update(
            {
                "Cache-Control": "private, no-store",
                "Referrer-Policy": "no-referrer",
                "X-Frame-Options": "DENY",
                "X-Content-Type-Options": "nosniff",
                "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
                "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; connect-src 'self'; style-src 'self' 'unsafe-inline'; form-action 'none'",
            }
        )
        return resp

    @phone.exception_handler(Invalid)
    async def invalid(req, exc):
        return reject(400, str(exc))

    @phone.exception_handler(RequestValidationError)
    async def validation(req, exc):
        return reject(422, "内容或日期格式有误，请核对后再试。")

    read = Depends(_read)

    def require_device(req: Request, conn=read):
        return access.authorize(conn, req.cookies.get(COOKIE, ""))

    auth = Depends(require_device)

    def require_shop(sid: int, device=auth, conn=read):
        if sid in device["stores"]:
            row = conn.execute("SELECT * FROM stores WHERE id=?", (sid,)).fetchone()
            if row:
                return dict(row)
        raise HTTPException(403, "这台手机未获得该店铺的查看权限。")

    shop = Depends(require_shop)

    @phone.post("/m/pair")
    def pair(req: Request, b: Pair):
        with db.connect() as conn:
            secret = access.pair(conn, b.code, req.cookies.get(COOKIE, ""))
        result = JSONResponse({"ok": True})
        result.set_cookie(
            COOKIE,
            secret,
            max_age=DEVICE_SECONDS,
            secure=True,
            httponly=True,
            samesite="strict",
            path="/",
        )
        return result

    @phone.post("/m/unbind")
    def unbind(b: Body, device=auth):
        with db.connect() as conn:
            access.revoke(conn, device["id"], device["user"])
        result = JSONResponse({"ok": True})
        result.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict", path="/")
        return result

    @phone.get("/m/session")
    def session(device=auth, conn=read):
        stores = [
            dict(
                id=sid,
                name=name,
                demo=bool(demo),
                live=not demo and ready(sid),
                ai=bool(access.approved(conn, device["id"], sid)),
            )
            for sid, name, demo in conn.execute("SELECT id,name,demo FROM stores ORDER BY id")
            if sid in device["stores"]
        ]
        return dict(
            label=device["label"],
            expires=device["expires"],
            stores=stores,
            today=today().isoformat(),
        )

    @phone.get("/m/{sid}/overview")
    def overview(sid: int, days: int = 14, end: str = "", store=shop, device=auth, conn=read):
        conn.execute("BEGIN")
        data = phone_data.overview(conn, store, span(end, days), days, revision(conn, sid) or 0)
        data["model"] = phone_data.approved_model(access, conn, device, sid)
        return data

    @phone.post("/m/{sid}/live")
    def live(sid: int, b: Refresh, store=shop, conn=read):
        with exclusive(refresh_locks[sid]):
            return phone_data.live(access, conn, store, b.history)

    @phone.get("/m/{sid}/ads")
    def ads(sid: int, days: int = 14, end: str = "", store=shop, device=auth, conn=read):
        conn.execute("BEGIN")
        sources = phone_data.sources(conn, sid, span(end, days), days)
        model = phone_data.approved_model(access, conn, device, sid)
        memory = []
        if model:
            memory = [
                fields(r, "id text local_only")
                for r in ad_memory.read(conn, sid, device["user"])["items"]
                if r["enabled"]
                and r["focus"] in ("all", "overview")
                and (model["provider"] == "ollama" or not r["local_only"])
            ]
        return dict(
            sources=sources,
            goals=ad_analysis.goals(conn, sid),
            memory=memory,
            revision=revision(conn, sid) or 0,
            model=model,
        )

    @phone.get("/m/{sid}/period/{report_id}")
    def period(sid: int, report_id: int, store=shop, conn=read):
        if not 0 < report_id < 2**63:
            raise Invalid("请重新选择报表。")
        conn.execute("BEGIN")
        saved = ad_periods.read(conn, sid, report_id)
        return dict(
            rows=[fields(r, phone_data.AD_FIELDS) for r in saved["rows"]],
            revision=revision(conn, sid) or 0,
        )

    @phone.post("/m/{sid}/chat")
    def chat(sid: int, b: Chat, store=shop, device=auth, conn=read):
        with exclusive(model_locks[sid]):
            conn.execute("BEGIN")
            return phone_data.chat(
                access, conn, device, store, span(b.end, b.days), revision(conn, sid) or 0, b
            )

    @phone.get("/{asset:path}", include_in_schema=False)
    def static(asset: str):
        path = FILES.get(asset)
        if not path:
            raise HTTPException(404, "无此页面")
        media = "application/manifest+json" if asset.endswith("webmanifest") else None
        return FileResponse(path, media_type=media)

    return phone
