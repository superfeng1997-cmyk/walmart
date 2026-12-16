"""The desktop grants access to particular shops, never a mobile administrator login."""

import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass

import segno
from fastapi import HTTPException

from . import connections, db, phone_network, subscriptions
from .imports import Invalid, clean

PAIR_SECONDS = 300
DEVICE_SECONDS = 30 * 86400
MAX_DEVICES = 12


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def model_id(model):
    # Bind consent to the exact connection without retaining a second copy of its API key.
    return digest(json.dumps([model.provider, model.name, model.key, model.binding]))


@dataclass(frozen=True, repr=False)
class Approval:
    owner: str
    expires: int
    connection: str
    key: str


def _device(conn, device_id, uid):
    row = conn.execute(
        "SELECT * FROM phone_devices WHERE id=? AND user=? AND expires>?",
        (device_id, uid, time.time()),
    ).fetchone()
    if not row:
        raise Invalid("设备已过期或已移除，请刷新。")
    return row


class PhoneAccess:
    def __init__(self):
        self.lock = threading.RLock()
        self.gateway = None
        self.pending = None
        self.approvals = {}
        self.seen = {}
        self.calls = defaultdict(deque)
        self.snapshots = {}
        self.last_fetch = {}
        self.warning = ""

    def active(self):
        return bool(self.gateway and self.gateway.alive())

    def require_network(self):
        if not self.active():
            raise Invalid("手机访问尚未开启，或 Tailscale 已断开。请在电脑上重新开启。")
        return self.gateway.network

    def _launch(self, net):
        from .phone_api import phone_app

        self._close()
        gateway = phone_network.Gateway(net)
        gateway.start(phone_app(self, gateway))
        self.gateway = gateway
        self.warning = ""

    def resume(self):
        with db.connect() as conn:
            row = conn.execute(
                """SELECT p.network FROM phone_startup p JOIN users u ON u.id=p.user
                   WHERE u.role='admin' AND u.active=1"""
            ).fetchone()
        if not row:
            return
        with self.lock:
            try:
                net = phone_network.inspect()
                if net.fingerprint != row["network"]:
                    raise Invalid(
                        "Tailscale 账号或本机地址已变化，已暂停自动开启。请重新核对并绑定。"
                    )
                self._launch(net)
            except Invalid as exc:
                self.warning = str(exc)
            except Exception:
                self.warning = phone_network.NO_SERVE

    def enable(self, conn, admin, remember):
        with self.lock:
            net = phone_network.inspect()
            if not self.active() or net != self.gateway.network:
                self._launch(net)
            conn.execute("DELETE FROM phone_startup")
            if remember:
                conn.execute(
                    "INSERT INTO phone_startup VALUES(?,?)", (admin["id"], net.fingerprint)
                )
            conn.commit()

    def _close(self):
        gateway, self.gateway = self.gateway, None
        self.approvals.clear()
        self.calls.clear()
        self.pending = None
        self.snapshots.clear()
        self.last_fetch.clear()
        if gateway:
            gateway.close()

    def stop(self, conn=None):
        with self.lock:
            if conn is not None:
                conn.execute("DELETE FROM phone_startup")
                conn.commit()
            self._close()
            self.warning = ""

    def signed_out(self, owner):
        with self.lock:
            if self.pending and self.pending["owner"] == owner:
                self.pending = None
            self.approvals = {k: a for k, a in self.approvals.items() if a.owner != owner}

    def model_changed(self, sid):
        with self.lock:
            self.approvals = {k: a for k, a in self.approvals.items() if k[1] != sid}

    def seller_changed(self, sid):
        with self.lock:
            for history in (True, False):
                self.snapshots.pop((sid, history), None)
                self.last_fetch.pop((sid, history), None)

    def status(self, conn, uid):
        with self.lock:
            now = int(time.time())
            if self.pending and self.pending["expires"] <= now:
                self.pending = None
            net = self.gateway.network if self.active() else None
            devices = []
            for row in conn.execute(
                "SELECT * FROM phone_devices WHERE user=? AND expires>? ORDER BY paired DESC",
                (uid, now),
            ):
                stores = json.loads(row["stores"])
                devices.append(
                    dict(
                        id=row["id"],
                        label=row["label"],
                        stores=stores,
                        paired=row["paired"],
                        expires=row["expires"],
                        seen=self.seen.get(row["id"]),
                        matches=not net or row["network"] == net.fingerprint,
                        ai=[sid for sid in stores if self.approved(conn, row["id"], sid)],
                    )
                )
            return dict(
                enabled=bool(net),
                url=net.url if net else "",
                devices=devices,
                now=now,
                remember=bool(
                    conn.execute("SELECT 1 FROM phone_startup WHERE user=?", (uid,)).fetchone()
                ),
                ticket=self.pending["id"] if self.pending else None,
                warning=self.warning
                or (
                    "手机连接已中断。请检查 Tailscale 并重新开启。"
                    if self.gateway and not net
                    else ""
                ),
            )

    def issue(self, conn, admin, label, store_ids):
        name = clean(label, 32)
        with self.lock:
            net = self.require_network()
            available = {row[0] for row in conn.execute("SELECT id FROM stores")}
            if not store_ids or not set(store_ids).issubset(available):
                raise Invalid("请至少选择一家可用店铺。")
            now = int(time.time())
            if (
                conn.execute(
                    "SELECT count(*) FROM phone_devices WHERE user=? AND expires>?",
                    (admin["id"], now),
                ).fetchone()[0]
                >= MAX_DEVICES
            ):
                raise Invalid("请先移除不再使用的设备。")
            token = secrets.token_urlsafe(32)
            pin = f"{secrets.randbelow(100_000_000):08}"
            # A URL fragment never goes to the reverse proxy or HTTP access logs.
            qr = segno.make(net.url + "/#pair=" + token, micro=False, error="m")
            image = qr.svg_data_uri(scale=5, border=4, dark="#102346", light="white")
            self.pending = dict(
                id=secrets.token_hex(10),
                owner=admin["_session"],
                user=admin["id"],
                label=name,
                stores=sorted(set(store_ids)),
                token=digest(token),
                pin=digest(pin),
                tries=5,
                expires=min(now + PAIR_SECONDS, admin["expires"]),
            )
            return dict(
                id=self.pending["id"],
                image=image,
                code=pin,
                url=net.url,
                expires=self.pending["expires"],
                now=now,
            )

    def cancel(self, ticket):
        with self.lock:
            if self.pending and self.pending["id"] == ticket:
                self.pending = None

    def pair(self, conn, code, previous=""):
        with self.lock:
            net = self.require_network()
            ticket = self.pending
            now = int(time.time())
            if (
                not ticket
                or ticket["expires"] <= now
                or not conn.execute(
                    """SELECT 1 FROM sessions s JOIN users u ON s.user=u.id
                   WHERE s.hash=? AND s.expires>? AND u.active=1 AND u.role='admin'""",
                    (ticket["owner"], now),
                ).fetchone()
            ):
                self.pending = None
                raise Invalid("配对码已过期或已使用，请在电脑重新生成。")
            if not hmac.compare_digest(digest(code), ticket["pin" if len(code) == 8 else "token"]):
                ticket["tries"] -= 1
                if not ticket["tries"]:
                    self.pending = None
                raise Invalid("配对码不正确。连续输错 5 次需在电脑重新生成。")
            secret = secrets.token_urlsafe(32)
            conn.execute("DELETE FROM phone_devices WHERE expires<=?", (now,))
            old = conn.execute(
                "SELECT id FROM phone_devices WHERE hash=? AND user=? AND network=?",
                (digest(previous), ticket["user"], net.fingerprint),
            ).fetchone()
            if old:
                conn.execute("DELETE FROM phone_devices WHERE id=?", (old["id"],))
            conn.execute(
                "INSERT INTO phone_devices VALUES(?,?,?,?,?,?,?,?)",
                (
                    secrets.token_hex(12),
                    digest(secret),
                    ticket["user"],
                    ticket["label"],
                    net.fingerprint,
                    json.dumps(ticket["stores"]),
                    now,
                    now + DEVICE_SECONDS,
                ),
            )
            conn.commit()
            if old:
                self._forget(old["id"])
            self.pending = None
            return secret

    def authorize(self, conn, secret):
        with self.lock:
            net = self.require_network()
            row = conn.execute(
                """SELECT p.id,p.user,p.label,p.stores,p.expires FROM phone_devices p
                   JOIN users u ON p.user=u.id WHERE p.hash=? AND p.network=? AND p.expires>?
                   AND u.active=1 AND u.role='admin'""",
                (digest(secret), net.fingerprint, time.time()),
            ).fetchone()
            if not row:
                raise HTTPException(401, "请在电脑端「手机访问」重新绑定本机。")
            self.seen[row["id"]] = int(time.time())
            return dict(row, stores=json.loads(row["stores"]))

    def _forget(self, device_id):
        self.seen.pop(device_id, None)
        self.approvals = {k: a for k, a in self.approvals.items() if k[0] != device_id}
        self.calls.pop(device_id, None)

    def revoke(self, conn, device_id, uid):
        with self.lock:
            conn.execute("DELETE FROM phone_devices WHERE id=? AND user=?", (device_id, uid))
            conn.commit()
            self._forget(device_id)

    def allow_ai(self, conn, admin, b):
        with self.lock:
            device = _device(conn, b.device, admin["id"])
            key = (b.device, b.store)
            if not b.allow:
                self.approvals.pop(key, None)
                return
            if device["network"] != self.require_network().fingerprint or b.store not in json.loads(
                device["stores"]
            ):
                raise Invalid("本机未授权此店铺。")
            model = connections.model(b.store)
            if (
                not model
                or not b.confirm
                or (model.provider, model.name, model.binding) != (b.provider, b.name, b.binding)
            ):
                raise Invalid("请核对当前模型并确认授权。")
            if model.provider == "codex":
                subscriptions.require(b.store, admin["_session"], model.binding)
            self.approvals[key] = Approval(
                admin["_session"], admin["expires"], model_id(model), secrets.token_hex(12)
            )

    def approved(self, conn, device, sid):
        with self.lock:
            key = (device, sid)
            grant = self.approvals.get(key)
            if grant:
                model = connections.model(sid)
                if (
                    model
                    and grant.expires > time.time()
                    and grant.connection == model_id(model)
                    and (
                        model.provider != "codex"
                        or subscriptions.matches(sid, grant.owner, model.binding)
                    )
                    and conn.execute(
                        "SELECT 1 FROM sessions WHERE hash=? AND expires>?",
                        (grant.owner, time.time()),
                    ).fetchone()
                ):
                    return grant, model
                self.approvals.pop(key, None)
            return None

    def limit_ai(self, device):
        with self.lock:
            now = time.monotonic()
            recent = self.calls[device]
            while recent and recent[0] < now - 60:
                recent.popleft()
            if len(recent) >= 6:
                raise HTTPException(429, "手机 AI 提问过于频繁，请稍后再试。")
            recent.append(now)
