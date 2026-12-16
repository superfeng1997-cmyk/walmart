"""Session- and store-scoped ChatGPT sign-in. All inference stays in the official CLI."""

import secrets
import time
from dataclasses import dataclass, field
from threading import Lock, Timer

from . import codex_install
from .codex_client import Client
from .imports import Invalid

_LOCK = Lock()
_START = Lock()
_EXPIRED = "ChatGPT 连接已变更或过期，请在「API 与 AI」重新登录并启用。"
_BUSY = "本店已在另一个工作台会话中登录 Codex，请先在原会话停用或重启工作台。"


@dataclass(repr=False)
class Login:
    owner: str
    client: Client
    expires: float
    # A public revision, never an OAuth credential. All requests also require the admin cookie.
    binding: str = field(default_factory=lambda: secrets.token_hex(16))
    names: list[str] = field(default_factory=list)
    timer: Timer | None = None

    def expire_after(self, seconds):
        if self.timer:
            self.timer.cancel()

        def expire():
            with _LOCK:
                if self.timer is not timer:
                    return
                self.timer = None
            self.client.close()

        timer = Timer(max(0, min(seconds, self.expires - time.time())), expire)
        self.timer = timer
        timer.daemon = True
        timer.start()

    def close(self):
        if self.timer:
            self.timer.cancel()
        self.client.close()


_logins: dict[int, Login] = {}


def clear(owner=None):
    with _LOCK:
        removed = [
            _logins.pop(sid)
            for sid, login in list(_logins.items())
            if owner is None or owner == login.owner
        ]
    for login in removed:
        login.close()


def _lookup(sid):
    with _LOCK:
        login = _logins.get(sid)
        return login if login and login.client.alive else None


def matches(sid, owner, binding):
    login = _lookup(sid)
    return bool(login and owner == login.owner and binding == login.binding)


def attached(sid, binding):
    login = _lookup(sid)
    return bool(login and login.binding == binding)


def require(sid, owner, binding):
    login = _lookup(sid)
    if not login or owner != login.owner or not binding or binding != login.binding:
        raise Invalid(_EXPIRED)
    return login


def release(sid, owner):
    with _LOCK:
        login = _logins.get(sid)
        if login and login.owner != owner and login.client.alive:
            raise Invalid(_BUSY)
        _logins.pop(sid, None)
    if login:
        login.close()


def start(sid, owner, expires):
    if not _START.acquire(blocking=False):
        raise Invalid("正在启动 Codex 登录，请稍后重试。")
    try:
        _start(sid, owner, expires)
    finally:
        _START.release()


def _start(sid, owner, expires):
    if _lookup(sid):
        raise Invalid("本店已有 Codex 连接。请先取消授权或停用，再切换账号。")
    with _LOCK:
        if any(x.client.alive and x.client.login_id for x in _logins.values()):
            raise Invalid("已有店铺等待浏览器授权，请先完成或取消上一次登录。")
    login = Login(owner, Client(), expires)
    try:
        login.client.begin()
        with _LOCK:
            _logins[sid] = login
        login.expire_after(300)
    except Exception:
        login.close()
        raise


def login_url(sid, owner, binding):
    login = require(sid, owner, binding)
    if not login.client.url:
        raise Invalid("本次登录已经结束，请返回工作台。")
    return login.client.url


def catalog(login):
    from .models import valid_name

    names = []
    for item in login.client.catalog():
        name = item.get("model") or item.get("id")
        if valid_name(name) and name not in names:
            names.append(name)
    if not names:
        raise Invalid("账号没有返回可用的 Codex 模型，请核对套餐权限并刷新列表。")
    login.names = names
    return names


def status(sid, owner, *, refresh=False):
    data = codex_install.status()
    login = _lookup(sid)
    if not login:
        return dict(data, state="ready" if data["installed"] else "missing")
    if login.owner != owner:
        return dict(data, state="elsewhere")
    try:
        authorized = login.client.authorized()
    except Invalid:
        release(sid, owner)
        raise
    if not authorized:
        return dict(data, state="waiting", binding=login.binding)
    if not login.names:
        login.expire_after(900)
    if not login.names or refresh:
        catalog(login)
    return dict(
        data, state="authorized", binding=login.binding, plan=login.client.plan, models=login.names
    )


def choose(sid, owner, binding, name):
    from .connections import Model

    login = require(sid, owner, binding)
    if name not in login.names:
        raise Invalid("请从当前 ChatGPT 账号的可用模型列表中选择。")
    return Model("codex", name, binding=binding)


def activate(sid, owner, binding):
    login = require(sid, owner, binding)
    login.expire_after(12 * 3600)


def generate(binding, name, prompt):
    with _LOCK:
        login = next((x for x in _logins.values() if x.binding == binding), None)
    if not login or name not in login.names or not login.client.alive:
        raise Invalid(_EXPIRED)
    return login.client.generate(name, prompt)
