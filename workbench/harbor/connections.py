"""Process-only, per-store connections. Only public_status may be sent to a browser."""

import os
from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock

from . import subscriptions
from .imports import Invalid


def credential(value: str) -> str:
    value = value.strip()
    if (
        not value
        or len(value) > 2048
        or not value.isascii()
        or not value.isprintable()
        or " " in value
    ):
        raise Invalid("请填写完整的凭据，检查是否包含空格、换行或非英文字符。")
    return value


@dataclass(frozen=True, repr=False)
class Seller:
    client_id: str
    secret: str
    verified: str = ""
    startup: bool = False


@dataclass(frozen=True, repr=False)
class Model:
    provider: str
    name: str
    key: str = ""
    verified: str = ""
    startup: bool = False
    binding: str = ""


@dataclass(frozen=True, repr=False)
class Advertiser:
    advertiser_id: str
    consumer_id: str
    token: str
    version: str
    sign: Callable[[bytes], bytes]
    verified: str = ""
    latest: str = ""


# A present None deliberately disables even a launch-time binding until the process stops.
_sellers: dict[int, Seller | None] = {}
_models: dict[int, Model | None] = {}
_advertisers: dict[int, Advertiser] = {}
_lock = Lock()


def clear():
    subscriptions.clear()
    with _lock:
        _sellers.clear()
        _models.clear()
        _advertisers.clear()


def seller(sid: int) -> Seller | None:
    with _lock:
        if sid in _sellers:
            return _sellers[sid]
    prefix = f"WM_{sid}_"
    cid = os.getenv(prefix + "CLIENT_ID", "").strip()
    secret = os.getenv(prefix + "CLIENT_SECRET", "").strip()
    return Seller(cid, secret, startup=True) if cid and secret else None


def model(sid: int) -> Model | None:
    with _lock:
        if sid in _models:
            current = _models[sid]
            if (
                current
                and current.provider == "codex"
                and not subscriptions.attached(sid, current.binding)
            ):
                _models[sid] = None
                return None
            return current
    name = os.getenv("HARBOR_MODEL", "").strip()
    return Model("ollama", name, startup=True) if name else None


def set_seller(sid: int, value: Seller | None):
    with _lock:
        _sellers[sid] = value


def set_model(sid: int, value: Model | None):
    with _lock:
        _models[sid] = value


def advertiser(sid: int) -> Advertiser | None:
    with _lock:
        return _advertisers.get(sid)


def set_advertiser(sid: int, value: Advertiser | None):
    with _lock:
        if value:
            _advertisers[sid] = value
        else:
            _advertisers.pop(sid, None)


def protect_text(sid: int, text: str):
    """Block accidental pastes in free text, including across connected stores."""
    account = seller(sid)
    private = [account.client_id, account.secret] if account else []
    with _lock:
        private.extend(m.key for m in _models.values() if m and m.key)
        for ads in _advertisers.values():
            private.extend((ads.token, ads.consumer_id))
        for wm in _sellers.values():
            if wm:
                private.extend((wm.client_id, wm.secret))
    if "PRIVATE KEY-----" in text or any(value and value in text for value in private):
        raise Invalid("请先移除卖家凭据、广告授权信息或模型密钥。")


def public_status(sid: int, admin: bool, demo: bool, owner=""):
    wm = None if demo else seller(sid)
    ai = model(sid)
    if ai and ai.provider == "codex" and not subscriptions.matches(sid, owner, ai.binding):
        ai = None
    ads = advertiser(sid) if admin and not demo else None
    return {
        "advertising": (
            {"suffix": ads.advertiser_id[-4:], "verified": ads.verified, "latest": ads.latest}
            if ads
            else None
        ),
        "marketplace": ({"verified": wm.verified, "startup": wm.startup} if admin and wm else None),
        "model": (
            {
                "provider": ai.provider,
                "name": ai.name,
                "verified": ai.verified,
                "startup": ai.startup,
                **({"binding": ai.binding} if ai.provider == "codex" else {}),
            }
            if ai and (admin or ai.provider == "ollama")
            else None
        ),
    }
