"""Process-only, per-store connections. Only public_status may be sent to a browser."""

import os
from dataclasses import dataclass
from threading import Lock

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


# A present None deliberately disables even a launch-time binding until the process stops.
_sellers: dict[int, Seller | None] = {}
_models: dict[int, Model | None] = {}
_lock = Lock()


def clear():
    with _lock:
        _sellers.clear()
        _models.clear()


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
            return _models[sid]
    name = os.getenv("HARBOR_MODEL", "").strip()
    return Model("ollama", name, startup=True) if name else None


def set_seller(sid: int, value: Seller | None):
    with _lock:
        _sellers[sid] = value


def set_model(sid: int, value: Model | None):
    with _lock:
        _models[sid] = value


def public_status(sid: int, admin: bool, demo: bool):
    wm = None if demo else seller(sid)
    ai = model(sid)
    return {
        "marketplace": ({"verified": wm.verified, "startup": wm.startup} if admin and wm else None),
        "model": (
            {
                "provider": ai.provider,
                "name": ai.name,
                "verified": ai.verified,
                "startup": ai.startup,
            }
            if ai and (admin or ai.provider == "ollama")
            else None
        ),
    }
