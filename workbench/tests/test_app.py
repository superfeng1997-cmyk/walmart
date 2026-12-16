import os
import secrets
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient

from harbor import db
from harbor.app import app, digest, pending
from harbor.db import today
from harbor.imports import SPECS


def day(n=0):
    return (today() + timedelta(days=n)).isoformat()


class Workspace(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        env = patch.dict(os.environ, HARBOR_DATA=d.name, HARBOR_MODEL="")
        env.start()
        self.addCleanup(env.stop)
        self.c = self.enterContext(
            TestClient(app, base_url="http://localhost", headers={"X-Harbor": "1"})
        )
        self.admin = {"name": "店长", "password": secrets.token_urlsafe(16)}
        self.post("setup", dict(self.admin, demo=False, store="Main"))
        self.post("stores", dict(name="Second"))
        self.sku = "A-001"
        self.save("products", "A-001,灯,19.99,PUBLISHED")
        self.addCleanup(pending.clear)

    def post(self, path, body, expect=200):
        response = self.c.post("/api/" + path, json=body)
        self.assertEqual(response.status_code, expect, (path, response.text[:200]))
        return response.json()

    def save(self, k, line, sid=1, expect=200):
        pack = self.post(f"{sid}/preview", dict(kind=k, content=SPECS[k][1] + "\n" + line), expect)
        if expect == 200:
            return self.post(f"{sid}/commit", dict(token=pack["token"]))

    def report(self, sid=1, n=2):
        r = self.c.get(f"/api/{sid}/report?days={n}")
        self.assertEqual(r.status_code, 200)
        return r.json()

    def test_shutdown_requires_managed_local_server_admin_same_origin_and_confirmation(self):
        payload = {"confirm": True}
        self.assertFalse(self.c.get("/api/session").json()["canShutdown"])
        self.post("shutdown", payload, 409)
        with patch.object(app.state, "request_shutdown", create=True) as stop:
            self.assertTrue(self.c.get("/api/session").json()["canShutdown"])
            self.post("shutdown", {}, 422)
            self.post("shutdown", {"confirm": "true"}, 422)
            self.post("shutdown", {"confirm": False}, 400)
            self.post("shutdown", {"confirm": True, "pid": 0}, 422)
            for headers in ({"Origin": "https://elsewhere.invalid"}, {"X-Harbor": ""}):
                reply = self.c.post("/api/shutdown", headers=headers, json=payload)
                self.assertEqual(reply.status_code, 403)
            self.post("logout", {})
            self.post("shutdown", payload, 401)
            stop.assert_not_called()
            self.post("login", self.admin)
            self.post("login", self.admin)
            self.assertEqual(self.post("shutdown", payload), {"ok": True})
            stop.assert_called_once_with()
            self.assertNotIn("harbor_session", self.c.cookies)
            with db.connect() as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)
            self.post("login", self.admin)
            self.assertEqual(self.report()["products"][0]["title"], "灯")

    def test_owner_store_isolation(self):
        self.save("products", "A-001,Other,0,PUBLISHED", 2)
        self.assertEqual(self.report()["products"][0]["title"], "灯")
        self.assertEqual(self.report(2)["products"][0]["title"], "Other")
        self.assertEqual(len(self.c.get("/api/session").json()["stores"]), 2)
        self.assertEqual(self.c.get("/api/999/report").status_code, 403)
        self.assertEqual(self.c.get("/api/999/daily?source=api").status_code, 403)
        self.save("products", "A-002,book,12.2,PUBLISHED", sid=999, expect=403)

    def test_legacy_logins_and_inflight_sessions_denied(self):
        for role, active in [("viewer", 1), ("operator", 1), ("admin", 0)]:
            with self.subTest(role=role, active=active):
                cookie = secrets.token_urlsafe()
                password = secrets.token_urlsafe()
                with db.connect() as conn:
                    uid = conn.execute(
                        "INSERT INTO users(name,password,role,active) VALUES(?,?,?,?)",
                        (role, db.password_hash(password), role, active),
                    ).lastrowid
                    conn.execute(
                        "INSERT INTO sessions VALUES(?,?,?)",
                        (digest(cookie), uid, int(time.time()) + 3600),
                    )
                self.c.cookies.clear()
                self.c.cookies.set("harbor_session", cookie)
                self.assertEqual(self.c.get("/api/session").json(), {"setup": False})
                self.assertEqual(self.c.get("/api/1/report").status_code, 401)
                self.assertEqual(self.c.get("/api/1/daily").status_code, 401)
                self.save("products", "A-002,book,12.2,PUBLISHED", expect=401)
                self.post("1/daily/refresh", {}, 401)
                self.post("1/connections/advertising", {"action": "check"}, 401)
                self.post("1/ask", {"question": "测试", "days": 2, "end": day()}, 401)
                self.post("stores", dict(name="never"), 401)
                self.post("login", dict(name=role, password=password), 400)
        self.c.cookies.clear()
        self.post("login", self.admin)
        self.assertEqual(len(self.report()["products"]), 1)
        self.assertEqual(len(self.c.get("/api/session").json()["stores"]), 2)

    def test_origin_password_setup_and_logout(self):
        self.assertEqual(
            self.c.post(
                "/api/logout", headers={"origin": "https://other.example"}, json={}
            ).status_code,
            403,
        )
        self.post("setup", dict(self.admin, demo=False, store="Test"), 400)
        new = secrets.token_urlsafe(24)
        self.post("password", dict(old=self.admin["password"], new=new))
        self.post("logout", {})
        self.assertEqual(self.c.get("/api/1/report").status_code, 401)
        self.post("login", self.admin, 400)
        self.post("login", dict(self.admin, password=new))
        self.report()

    def test_custom_date_boundaries_and_previous_period(self):
        self.save(
            "orders",
            "old,1,A-001,2024-02-25,6,60,Delivered\n"
            "first,1,A-001,2024-02-28,3,30,Delivered\n"
            "leap,1,A-001,2024-02-29,4,40,Delivered\n"
            "last,1,A-001,2024-03-01,5,50,Delivered\n"
            "out,1,A-001,2024-03-02,9,90,Delivered",
        )
        r = self.c.get("/api/1/report?days=3&end=2024-03-01").raise_for_status().json()
        self.assertEqual((r["start"], r["end"]), ("2024-02-28", "2024-03-01"))
        self.assertEqual([d["units"] for d in r["daily"]], [3, 4, 5])
        self.assertEqual((r["total"]["units"], r["before"]["units"]), (12, 6))
        self.assertEqual([o["po"] for o in r["orders"]], ["last", "leap", "first"])
        self.assertEqual(r["matrix"]["dates"][0], day())
        sku = self.c.get("/api/1/report?days=1&end=2024-02-29&sku=A-001").json()
        self.assertEqual(sku["products"][0]["stats"]["units"], 4)
        self.assertEqual(sku["before"]["units"], 3)

    def test_custom_date_limits(self):
        limit = self.c.get("/api/session").json()["reportDays"]
        self.assertEqual(limit, 90)
        r = self.c.get(f"/api/1/report?days={limit}&end={day()}").raise_for_status().json()
        self.assertEqual((r["start"], r["end"], len(r["daily"])), (day(-89), day(), 90))
        for query in (
            "days=0",
            "days=91",
            "days=2&end=2000-01-01",
            "days=1&end=2024-02-30",
            f"days=1&end={day(1)}",
        ):
            with self.subTest(query=query):
                self.assertEqual(self.c.get("/api/1/report?" + query).status_code, 400)

    def test_cash_flow_and_versions(self):
        self.save(
            "orders",
            f"po1,1,A-001,{day(-2)},2,40,Shipped\npo1,2,A-001,{day(-2)},1,20,Cancelled\npo2,1,A-001,{day(-1)},1,20,Delivered",
        )
        self.assertIsNone(self.report()["total"]["pre"])
        self.save("costs", f"A-001,{day(-2)},5,1,1,2,1,10\nA-001,{day(-1)},6,1,1,2,1,10")
        self.save("refunds", f"event,{day(-1)},A-001,3,credit")
        self.save("ads", f"{day(-1)},A-001,sp,lamp,18,4,20")
        a = self.report()["total"]
        self.assertEqual(
            [
                a[k]
                for k in [
                    "units",
                    "orders",
                    "cancelled",
                    "sales",
                    "goods",
                    "fees",
                    "refunds",
                    "pre",
                ]
            ],
            [3, 2, 0, 6000, 2200, 1500, 300, 2000],
        )
        self.assertIsNone(a["profit"])
        self.post("1/coverage", dict(start=day(-2), end=day(-1), complete=True))
        self.assertEqual(self.report()["total"]["profit"], 1600)
        self.save("payouts", f"{day(-2)},A-001,30")
        self.assertIsNone(self.report()["total"]["settled"])
        self.save("payouts", f"{day(-1)},A-001,11")
        self.assertEqual(self.report()["total"]["settled"], 1500)
        self.post("1/coverage", dict(start=day(-2), end=day(-2), complete=False))
        self.assertIsNone(self.report()["total"]["profit"])

    def test_import_guards(self):
        self.save("products", "B,Chair,10,PUBLISHED\nB,Chair,11,PUBLISHED", expect=400)
        self.save("products", "B,Chair,10,PUBLISHED\nC,Chair,10.111,PUBLISHED", expect=400)
        self.assertEqual(len(self.report()["products"]), 1)
        self.save("stock", f"A-001,8,5,,{day()}", expect=400)
        self.save("stock", f"B,8,0,,{day()}", expect=400)
        self.save("stock", f"A-001,8,0,,{day()}")
        self.save("stock", f"A-001,0,0,,{day(-1)}", expect=400)
        self.save("products", "A-001,Updated,40.5,PUBLISHED")
        self.assertEqual(self.report()["products"][0]["stock"], 8)
        self.post(
            "1/preview",
            dict(kind="products", content="sku,title,price,listing,address\nA,t,1,PUBLISHED,x"),
            400,
        )
        self.post("1/preview", dict(kind="users", content="id\n1"), 400)

    def test_idempotency_and_rounding(self):
        for _ in range(2):
            self.save(
                "orders",
                f"a,1,A-001,{day(-1)},1,10.01,Created\na,2,A-001,{day(-1)},2,10.01,Shipped",
            )
        self.save("costs", f"A-001,{day(-1)},0,0,0,0,0,50")
        a = self.report()["total"]
        self.assertEqual((a["orders"], a["units"], a["fees"]), (1, 3, 1002))

    def test_token_bound_to_store_revision_and_single_use(self):
        def preview():
            return self.post(
                "1/preview",
                dict(kind="products", content="sku,title,price,listing\nB,box,4,PUBLISHED"),
            )

        p = dict(token=preview()["token"])
        self.post("2/commit", p, 400)
        self.post("1/plan", dict(lead=20, safety=7, cycle=5))
        self.post("1/commit", p, 400)
        self.assertEqual(len(self.report()["products"]), 1)
        p = dict(token=preview()["token"])
        self.post("1/commit", p)
        self.post("1/commit", p, 400)

    def test_inventory_eta_forecast(self):
        self.save("orders", f"po,1,A-001,{day(-1)},60,60,Delivered")
        self.save("stock", f"A-001,10,40,{day(10)},{day()}")
        p = self.report(n=1)["products"][0]
        self.assertEqual((p["daily"], p["buy"], p["delayed"], p["risk"]), (2, 90, True, "urgent"))
        self.save("stock", f"A-001,10,40,{day(80)},{day()}")
        self.assertEqual(self.report(n=30)["products"][0]["buy"], 130)
        self.save("stock", f"A-001,0,40,{day(-1)},{day()}")
        p = self.report()["products"][0]
        self.assertEqual((p["buy"], p["risk"]), (140, "empty"))

    def test_retired_routes_and_fresh_schema(self):
        for path in ("users", "1/tasks"):
            self.assertEqual(self.c.get("/api/" + path).status_code, 404)
            self.post(path, {}, 404)
        self.assertTrue({"members", "tasks"}.isdisjoint(self.report()))
        with db.connect() as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT name FROM sqlite_master WHERE name IN ('access', 'tasks')"
                ).fetchall(),
                [],
            )
            for action in ["任务 · 检查", "维护成员权限 · 历史用户", "更新备货参数"]:
                db.audit(conn, 1, "店长", action)
        actions = [item["action"] for item in self.report()["log"]]
        self.assertIn("更新备货参数", actions)
        self.assertNotIn("任务 · 检查", actions)
        self.assertNotIn("维护成员权限 · 历史用户", actions)

    def test_no_ai_by_default(self):
        self.post("1/ask", dict(end=day(), days=7, question="test"), 400)

    def test_simultaneous_requests(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertTrue(all(pool.map(lambda n: self.report(n=n)["days"] == n, range(1, 29))))

    def test_parent_units_and_zero_missing(self):
        self.save("products", "A-002,Blue,13,PUBLISHED\nB,Z,22,PUBLISHED")
        self.save("variants", "A-001,ABC,灯\nA-002,ABC,灯")
        self.save(
            "orders",
            f"p,1,A-001,{day()},7,70,Created\np,2,A-002,{day()},5,50,Cancelled\np,3,A-002,{day()},2,20,Shipped\np2,1,B,{day()},4,40,Shipped\np3,1,A-002,{day(-15)},6,60,Delivered\np4,1,A-002,{day(-16)},90,90,Delivered",
        )
        data = self.report(n=30)["matrix"]
        self.assertEqual(data["dates"], [day(-i) for i in range(16)])
        self.assertEqual(data["units"], [13] + [None] * 14 + [6])
        self.assertEqual(data["groups"][0]["units"], [9] + [None] * 14 + [6])
        self.assertEqual(data["groups"][0]["children"][0]["units"][-1], 0)
        self.assertEqual(data["groups"][0]["children"][1]["units"][0], 2)
        self.assertEqual(data["meta"][0]["source"], "csv")
        self.assertEqual(data, self.report(n=1)["matrix"])
        self.save("variants", "A-002,,")
        self.assertEqual(len(self.report()["matrix"]["groups"]), 3)
        self.save("variants", "A-002,ABC,X\nA-001,ABC,Y", expect=400)

    def test_daily_is_not_limited_by_detail_cap(self):
        self.save("orders", "\n".join(f"{n},1,A-001,{day()},2,12,Created" for n in range(350)))
        j = self.c.get("/api/1/report?end=" + day() + "&days=1").json()
        self.assertEqual(len(j["orders"]), 250)
        self.assertEqual(j["matrix"]["units"][0], 700)
        self.assertEqual(j["matrix"]["units"][0], j["total"]["units"])

    def test_refresh_is_separate_and_atomic(self):
        from harbor.imports import Invalid

        self.save("orders", f"a,1,A-001,{day()},1,12,Created")
        self.save("variants", "A-001,lamps,Lamps")
        with (
            patch("harbor.app.ready", return_value=True),
            patch("harbor.daily.Marketplace.fetch") as fetch,
        ):
            fetch.return_value = [
                dict(day=day(), sku="A-001", units=2),
                dict(day=day(), sku="new", units=4),
            ]
            a = self.post("1/daily/refresh", {})
            self.assertEqual(a["units"][0], 6)
            self.assertEqual(a["skuCount"], 2)
            self.assertEqual(a["groups"][0]["unknown"], True)
            fetch.return_value = [dict(day=day(), sku="A-001", units=3)]
            a = self.post("1/daily/refresh", {})
            self.assertEqual(a["units"][0], 3)
            fetch.return_value = [dict(day=day(-1), sku="A-001", units=6)]
            a = self.post("1/daily/refresh", dict(history=True))
            self.assertEqual(a["units"], [3, 6] + [0] * 14)
            fetch.side_effect = Invalid("failed request")
            self.post("1/daily/refresh", {}, 400)
            self.assertEqual(self.c.get("/api/1/daily?source=api").json(), a)
            fetch.side_effect = None
            fetch.return_value = []
            self.assertEqual(self.post("1/daily/refresh", {})["units"][0], 0)
        self.assertEqual(self.report()["matrix"]["units"][0], 1)
        self.assertIsNone(self.c.get("/api/2/daily?source=api").json()["units"][0])

    def test_partial_snapshot_does_not_become_full_day(self):
        with (
            patch("harbor.app.ready", return_value=True),
            patch("harbor.daily.Marketplace.fetch", return_value=[]),
        ):
            self.post("1/daily/refresh", {})
        with patch("harbor.daily.today", return_value=today() + timedelta(days=1)):
            self.assertIsNone(self.c.get("/api/1/daily?source=api").json()["units"][1])

    def test_manual_group_priority(self):
        with patch(
            "harbor.app.Marketplace.fetch",
            return_value=[
                dict(sku="A-001", title="lamp", listing="PUBLISHED", price=100, parent="VARIANTS")
            ],
        ):

            def pull():
                preview = self.post("1/preview", dict(kind="products", source="api"))
                self.post("1/commit", dict(token=preview["token"]))

            pull()
            self.assertEqual(self.report()["matrix"]["groups"][0]["sku"], "VARIANTS")
            self.save("variants", "A-001,L1,Desk")
            pull()
            self.assertEqual(self.report()["matrix"]["groups"][0]["sku"], "L1")
            self.save("products", "A-001,New,22,PUBLISHED")
            self.assertEqual(self.report()["matrix"]["groups"][0]["sku"], "L1")
