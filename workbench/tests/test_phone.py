"""Exercise both ends of the private network boundary without a real account or third-party calls."""

import base64
import json
import os
import secrets
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from codex_fixture import MODEL, simulated_codex
from fastapi.testclient import TestClient
from test_ad_analysis import KEYWORDS

from backup import backup
from harbor import connections, db, models, phone_network, subscriptions
from harbor.app import app, phones
from harbor.imports import Invalid
from harbor.phone_api import COOKIE

NET = phone_network.Network("tailscale", "office.test.ts.net", "owner@example.invalid")
HEADERS = {
    "X-Forwarded-Proto": "https",
    "Tailscale-User-Login": NET.login,
    "Origin": NET.url,
    "X-Harbor-Phone": "1",
}


class Loopback:
    def __init__(self, network):
        self.network = network
        self.up = False

    def start(self, phone):
        self.app = phone
        self.up = True

    def alive(self):
        return self.up

    def close(self):
        self.up = False


class Phone(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.folder = Path(tmp)
        self.enterContext(
            patch.dict(
                os.environ, HARBOR_DATA=tmp, HARBOR_MODEL="", WM_1_CLIENT_ID="", WM_2_CLIENT_ID=""
            )
        )
        self.inspect = self.enterContext(patch.object(phone_network, "inspect", return_value=NET))
        self.enterContext(patch.object(phone_network, "Gateway", Loopback))
        self.c = self.enterContext(
            TestClient(app, base_url="http://127.0.0.1", headers={"X-Harbor": "1"})
        )
        self.owner = dict(name="经营者", password=secrets.token_urlsafe(20))
        self.desktop("setup", dict(self.owner, demo=True))
        self.desktop("stores", dict(name="Second"))
        self.inspect.assert_not_called()
        self.assertFalse(self.status()["enabled"])
        self.desktop("phone/enable", {"remember": True})
        self.phone = self.client()

    def client(self):
        return self.enterContext(
            TestClient(
                phones.gateway.app, base_url=NET.url, client=("127.0.0.1", 52001), headers=HEADERS
            )
        )

    def desktop(self, path, body, expected=200):
        resp = self.c.post("/api/" + path, json=body)
        self.assertEqual(resp.status_code, expected, (path, resp.text[:150]))
        return resp.json()

    def status(self):
        return self.c.get("/api/phone/status").raise_for_status().json()

    def ticket(self, stores=None):
        return self.desktop("phone/issue", dict(label="手机 A", stores=stores or [1]))

    def pair(self, stores=None):
        ticket = self.ticket(stores)
        self.assertTrue(ticket["image"].startswith("data:image/svg+xml"))
        self.assertEqual(ticket["expires"] - ticket["now"], 300)
        r = self.phone.post("/m/pair", json={"code": ticket["code"]})
        self.assertEqual(r.status_code, 200, r.text[:200])
        for check in ("Secure", "HttpOnly", "SameSite=strict", "Path=/"):
            self.assertIn(check, r.headers["set-cookie"])
        self.assertIsNone(self.status()["ticket"])
        return self.status()["devices"][0]["id"]

    def post(self, path, body, status=200):
        r = self.phone.post("/m/" + path, json=body)
        self.assertEqual(r.status_code, status, (path, r.text[:170]))
        return r.json()

    def get(self, path):
        return self.phone.get("/m/" + path).raise_for_status().json()

    def test_one_time_codes_expiry_cancellation_and_guess_limit(self):
        ticket = self.ticket()
        code = ticket["code"]
        wrong = "00000000" if code != "00000000" else "11111111"
        for _ in range(5):
            self.post("pair", dict(code=wrong), 400)
        self.post("pair", dict(code=code), 400)
        a = self.ticket()
        b = self.ticket()
        self.post("pair", dict(code=a["code"]), 400)
        self.desktop("phone/cancel", dict(ticket=b["id"]))
        self.post("pair", dict(code=b["code"]), 400)
        current = self.ticket()
        phones.pending["expires"] = 0
        self.post("pair", dict(code=current["code"]), 400)
        fresh = self.ticket()
        self.post("pair", dict(code=fresh["code"]))
        self.post("pair", dict(code=fresh["code"]), 400)
        secret = self.phone.cookies[COOKIE]
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM phone_devices").fetchone()
            self.assertNotIn(secret, repr(tuple(row)))
            self.assertEqual(row["expires"] - row["paired"], 30 * 86400)
            conn.execute("UPDATE phone_devices SET expires=1")
        self.assertEqual(self.phone.get("/m/session").status_code, 401)

    def test_repair_replaces_only_this_browser_and_clears_its_previous_authorization(self):
        old = self.pair([1, 2])
        copy = self.client()
        copy.cookies.update(self.phone.cookies)
        other = self.client()
        ticket = self.ticket([2])
        other.post("/m/pair", json={"code": ticket["code"]}).raise_for_status()
        ticket = self.ticket([1])
        self.post("pair", dict(code=ticket["code"]))
        devices = self.status()["devices"]
        self.assertEqual(len(devices), 2)
        self.assertNotIn(old, [d["id"] for d in devices])
        self.assertEqual(copy.get("/m/session").status_code, 401)
        self.assertEqual(other.get("/m/2/overview").status_code, 200)
        self.assertEqual(self.phone.get("/m/2/overview").status_code, 403)

    def test_only_one_phone_can_redeem_same_ticket(self):
        code = self.ticket()["code"]
        devices = [self.client() for i in range(4)]
        with ThreadPoolExecutor(4) as pool:
            codes = list(
                pool.map(lambda c: c.post("/m/pair", json=dict(code=code)).status_code, devices)
            )
        self.assertEqual(sorted(codes), [200, 400, 400, 400])
        self.assertEqual(len(self.status()["devices"]), 1)

    def test_identity_origin_and_separate_api(self):
        self.assertEqual(self.phone.get("/m/session").status_code, 401)
        self.assertEqual(self.c.get("/m/session").status_code, 404)
        code = self.ticket()["code"]
        for headers in (
            {"Host": "local.invalid"},
            {"X-Forwarded-Proto": "http"},
            {"Tailscale-User-Login": "other@example.invalid"},
            {"Tailscale-Funnel-Request": "?1"},
            {"Origin": "https://example.invalid"},
            {"X-Harbor-Phone": ""},
        ):
            self.assertEqual(
                self.phone.post("/m/pair", json={"code": code}, headers=headers).status_code, 403
            )
        self.pair()
        for path in (
            "/api/session",
            "/api/1/report",
            "/docs",
            "/web/app.js",
            "/openapi.json",
            "/../backup.py",
        ):
            self.assertEqual(self.phone.get(path).status_code, 404)
        for path in (
            "/api/login",
            "/api/1/connections/model",
            "/api/1/commit",
            "/api/shutdown",
            "/m/1/plan",
            "/m/1/preview",
        ):
            self.assertIn(self.phone.post(path, json={}).status_code, (404, 405))
        self.assertEqual(self.c.get("/api/session").status_code, 200)
        self.desktop("logout", {})
        self.desktop("phone/issue", {"label": "x", "stores": [1]}, 401)
        self.desktop("phone/stop", {}, 401)
        self.assertEqual(self.phone.get("/m/session").status_code, 200)

    def test_store_and_data_minimization(self):
        self.pair()
        session = self.get("session")
        self.assertEqual([r["id"] for r in session["stores"]], [1])
        self.assertNotIn("user", session)
        for path in ["2/overview", "2/ads", "2/period/1"]:
            self.assertEqual(self.phone.get("/m/" + path).status_code, 403)
        self.post("2/live", {}, 403)
        self.assertEqual(self.phone.get("/m/1/overview?days=91").status_code, 400)
        desktop = self.c.get("/api/1/report?days=15").json()
        result = self.get("1/overview?days=15")
        self.assertEqual(len(result["products"]), 64)
        self.assertEqual(len(result["matrix"]["dates"]), 16)
        self.assertEqual(result["matrix"], desktop["matrix"])
        for k, v in result["total"].items():
            self.assertEqual(v, desktop["total"][k])
        self.assertFalse({"orders", "log", "refunds", "adMemory", "brief"}.intersection(result))
        self.assertFalse({"cost", "rivals", "price"}.intersection(result["products"][0]))
        self.assertNotIn(self.owner["password"], json.dumps(result))
        self.assertIn("no-store", self.phone.get("/m/session").headers["cache-control"])

    def test_explicit_revoke_unbind_password_and_stop(self):
        device = self.pair()
        self.desktop("phone/revoke", {"device": device})
        self.assertEqual(self.phone.get("/m/session").status_code, 401)
        self.pair()
        self.post("unbind", {})
        self.assertNotIn(COOKIE, self.phone.cookies)
        self.assertFalse(self.status()["devices"])
        self.pair()
        self.desktop("phone/stop", {})
        self.assertFalse(self.status()["enabled"])
        self.assertFalse(self.status()["remember"])
        self.assertEqual(self.phone.get("/m/session").status_code, 403)
        self.desktop("phone/enable", {"remember": True})
        self.desktop("password", {"old": self.owner["password"], "new": secrets.token_urlsafe(24)})
        self.assertFalse(self.status()["enabled"])
        self.assertFalse(self.status()["devices"])
        self.assertFalse(self.status()["remember"])

    def test_startup_network_is_pinned_and_backups_have_no_grants(self):
        self.pair()
        with closing(sqlite3.connect(backup(self.folder / "copies"))) as copy:
            for table in ("sessions", "phone_startup", "phone_devices"):
                self.assertEqual(copy.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)
        phones.stop()
        phones.resume()
        other = self.client()
        other.cookies.update(self.phone.cookies)
        self.assertEqual(other.get("/m/session").status_code, 200)
        phones.stop()
        self.inspect.return_value = phone_network.Network("tailscale", "new.test.ts.net", NET.login)
        phones.resume()
        self.assertFalse(self.status()["enabled"])
        self.assertIn("变化", self.status()["warning"])

    def test_walmart_transient_data_does_not_write_sales_cache(self):
        self.pair([2])
        connections.set_seller(2, connections.Seller("seller-private", "seller-secret"))
        now = db.today()

        def response(source, days, through=None, quantities_only=False):
            self.assertEqual(source, "orders")
            self.assertTrue(quantities_only)
            return [dict(day=(through or now).isoformat(), sku="new", units=days)]

        with patch("harbor.daily.Marketplace.fetch", side_effect=response) as fetch:
            a = self.post("2/live", {})
            self.assertEqual(a["matrix"]["units"][0], 1)
            self.assertIsNone(a["matrix"]["units"][1])
            self.assertEqual(self.post("2/live", {}), a)
            b = self.post("2/live", {"history": True})
            self.assertEqual(b["matrix"]["units"][:3], [1, 15, 0])
            self.assertEqual(fetch.call_count, 2)
        with db.connect() as conn:
            self.assertEqual(
                conn.execute("SELECT count(*) FROM sales_cache WHERE store=2").fetchone()[0], 0
            )
        self.assertNotIn("seller-secret", json.dumps(self.get("session")))
        self.assertEqual(self.get("2/overview")["matrix"]["units"][0], None)

    def allow_ai(self, device, **model):
        return self.desktop(
            "phone/ai", dict(device=device, store=1, allow=True, confirm=True, **model)
        )

    def test_last_good_counts_retain_warning_and_clear_when_disconnected(self):
        self.pair([2])
        connections.set_seller(2, connections.Seller("fixture", "fake-value"))
        one = [dict(day=db.today().isoformat(), sku="live", units=7)]
        with patch(
            "harbor.daily.Marketplace.fetch", side_effect=[one, Invalid("订单读取失败")]
        ) as fetch:
            self.assertFalse(self.post("2/live", {})["warning"])
            key = (2, False)
            fp, day, at, data = phones.snapshots[key]
            phones.snapshots[key] = (fp, day, at - 500, data)
            for _ in range(2):
                out = self.post("2/live", {})
                self.assertIn("读取失败", out["warning"])
                self.assertEqual(out["matrix"]["units"][0], 7)
            self.assertEqual(fetch.call_count, 2)
        self.desktop("2/connections/marketplace", {"action": "disconnect"})
        self.assertFalse(phones.snapshots)
        self.assertFalse(phones.last_fetch)
        self.post("2/live", {}, 400)

    def test_all_time_report_is_separate_and_uses_exact_authorized_store(self):
        device = self.pair([1, 2])
        batch = dict(
            kind="ads", content=base64.b64encode(KEYWORDS.encode()).decode(), source="upload"
        )
        mapping = self.desktop("2/preview", batch)["match"]["mapping"]
        preview = self.desktop(
            "2/preview", dict(batch, mapping=mapping, all_time=True, attribution_days="14")
        )
        report_id = self.desktop("2/commit", {"token": preview["token"]})["report_id"]
        data = self.get("2/ads?days=7")
        self.assertEqual(len(data["sources"]), 1)
        source = data["sources"][0]
        self.assertTrue(source["all_time"])
        self.assertEqual(source["scope"], "period")
        self.assertEqual(source["report_id"], report_id)
        self.assertNotIn("rows", source)
        self.assertEqual(self.phone.get(f"/m/1/period/{report_id}").status_code, 400)
        sample = self.get(f"2/period/{report_id}")
        self.assertEqual(len(sample["rows"]), 2)
        self.assertEqual(sum(row["spend"] for row in sample["rows"]), 1600)
        self.assertEqual(self.get("2/overview?days=7")["total"]["spend"], 0)
        connections.set_model(2, connections.Model("ollama", "demo"))
        self.desktop(
            "phone/ai",
            dict(device=device, store=2, allow=True, confirm=True, provider="ollama", name="demo"),
        )
        status = self.get("session")
        self.assertEqual([s["ai"] for s in status["stores"]], [False, True])
        ask = dict(
            grant=self.get("2/ads")["model"]["grant"],
            days=7,
            end=status["today"],
            revision=sample["revision"],
            question="为什么",
            selection=dict(
                scope="period",
                level=source["level"],
                window=source["window"],
                report_id=report_id,
                dimension="search",
                keys=[["lamp for office"]],
                **data["goals"],
            ),
        )
        with patch.object(models, "generate", return_value="建议 [A01]") as generate:
            self.post("2/chat", ask)
            prompt = generate.call_args.args[1]
            self.assertIn("全部时间", prompt)
            for label in ("lamp for office", "bedside lamp", "private-campaign", "55551"):
                self.assertNotIn(label, prompt)
        self.desktop("2/connections/model", dict(action="disconnect", provider="ollama"))
        self.assertFalse(self.get("session")["stores"][1]["ai"])
        self.post("2/chat", ask, 403)

    def test_ai_approval_cost_confirmation_store_and_connection_revocation(self):
        device = self.pair()
        key = secrets.token_urlsafe(26)
        connections.set_model(1, connections.Model("openai", "test-model", key))
        snapshot = self.get("1/overview")
        self.assertIsNone(snapshot["model"])
        b = dict(
            end=snapshot["end"],
            days=14,
            question="比较利润",
            revision=snapshot["revision"],
            grant="0" * 24,
        )
        self.post("1/chat", b, 403)
        self.allow_ai(device, provider="openai", name="test-model")
        b["grant"] = self.get("1/overview")["model"]["grant"]
        with patch.object(models, "generate", return_value="上期较低") as generate:
            self.post("1/chat", b, 400)
            self.post("1/chat", dict(b, question=key, confirm_cloud=True), 400)
            generate.assert_not_called()
            result = self.post("1/chat", dict(b, confirm_cloud=True))
            self.assertNotIn(key, generate.call_args.args[1])
            b.update(question="为什么", conversation=result["conversation"])
            self.post("1/chat", b, 400)
            self.post("1/chat", dict(b, confirm_cloud=True))
            self.assertIn("上期较低", generate.call_args.args[1])
            b["conversation"]["turns"][0]["answer"] = "修改"
            self.post("1/chat", dict(b, confirm_cloud=True), 400)
            connections.set_model(1, connections.Model("openai", "test-model", "another-account"))
            self.post("1/chat", dict(b, confirm_cloud=True), 403)
            self.assertEqual(generate.call_count, 2)
        self.allow_ai(device, provider="openai", name="test-model")
        self.desktop("logout", {})
        self.assertIsNone(self.get("1/overview")["model"])

    def test_subscription_is_controlled_by_the_computer_and_rechecked(self):
        device = self.pair()
        with simulated_codex():
            waiting = self.desktop("1/connections/codex", {"action": "login"})
            client = subscriptions._lookup(1).client
            client.finish()
            self.desktop("1/connections/codex", {"action": "status"})
            model = dict(provider="codex", name=MODEL, binding=waiting["binding"])
            self.desktop("1/connections/model", dict(model, action="enable", confirm_cost=True))
            self.allow_ai(device, **model)
            snapshot = self.get("1/overview")
            self.assertNotIn(model["binding"], json.dumps(snapshot))
            self.assertEqual(snapshot["model"]["provider"], "codex")
            ask = dict(
                days=14,
                end=snapshot["end"],
                revision=snapshot["revision"],
                grant=snapshot["model"]["grant"],
                question="查看库存风险。",
            )
            self.post("1/chat", ask, 400)
            self.assertEqual(client.prompts, [models.PROBE])
            ask["confirm_cloud"] = True
            self.assertIn("简报示例", self.post("1/chat", ask)["answer"])
            self.assertEqual(len(client.prompts), 2)
            self.desktop("logout", {})
            self.post("1/chat", ask, 403)
            self.assertIsNone(self.get("1/overview")["model"])
            self.assertFalse(client.alive)

    def test_mobile_ad_analysis_rebuilds_real_data_and_opt_in_memories(self):
        device = self.pair()
        for version, local in enumerate([False, True]):
            self.desktop(
                "1/ad-memory",
                dict(
                    version=version,
                    action="add",
                    rule=dict(text="本机偏好" if local else "优先毛利", local_only=local),
                ),
            )
        connections.set_model(1, connections.Model("deepseek", "demo-ai", "hidden-value"))
        self.allow_ai(device, provider="deepseek", name="demo-ai")
        data = self.get("1/ads")
        self.assertEqual(len(data["memory"]), 1)
        self.assertNotIn("本机偏好", json.dumps(data, ensure_ascii=False))
        src = data["sources"][0]
        row = src["rows"][0]
        detail = [
            [
                row.get(k, "")
                for k in ("sku", "item", "campaign", "group", "term", "search", "match")
            ]
        ]
        b = dict(
            grant=data["model"]["grant"],
            question="给出依据",
            revision=data["revision"],
            days=14,
            end=(db.today() - timedelta(days=1)).isoformat(),
            confirm_cloud=True,
            selection=dict(
                scope=src["scope"],
                level=src["level"],
                window=src["window"],
                dimension="detail",
                keys=detail,
                memory_ids=[data["memory"][0]["id"]],
                **data["goals"],
            ),
        )
        with patch.object(models, "generate", return_value="先核对 [A01]") as generate:
            result = self.post("1/chat", b)
            prompt = generate.call_args.args[1]
            self.assertIn("优先毛利", prompt)
            self.assertNotIn(row["sku"], prompt)
            self.assertNotIn("本机偏好", prompt)
            self.post("1/chat", dict(b, question="继续", conversation=result["conversation"]))
            self.assertIn("先核对 [A01]", generate.call_args.args[1])
            b["selection"]["keys"] = [["other"]]
            self.post("1/chat", b, 400)
