"""Native uploads, accounting isolation, signed read-only ad checks and personal briefs."""

import base64
import io
import json
import os
import secrets
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from zipfile import ZipFile

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient
from openpyxl import Workbook

from harbor import advertising, connections, db
from harbor.app import app, pending
from harbor.imports import Invalid
from harbor.reports import attribution, day

DATE = "2026-01-02"
PRODUCTS = """Item ID,SKU,Product Name,Price,Published Status,Variant Group ID,Brand
101001,HB-A,Red Lamp,$20.25,PUBLISHED,L-1,Harbor
101002,HB-B,Blue Lamp,$23.75,PUBLISHED,L-1,Harbor
"""
AD_HEADERS = "Date,Campaign ID,Campaign Name,Ad Group ID,Item ID,Clicks,Ad Spend,Total Attributed Sales (14 Days),Total Attributed Sales (30 Days)"
ADS = (
    AD_HEADERS
    + """
01/02/2026,0002,A,30,101001,"1,010","$1,002.50",$2945.20,$3200.99
2026-01-02,0003,B,40,101002,25,USD 6.31,0,80
"""
)


def encoded(raw):
    if isinstance(raw, str):
        raw = raw.encode("utf-8-sig")
    return base64.b64encode(raw).decode()


def spreadsheet(rows):
    book = Workbook()
    for row in rows:
        book.active.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def zipped(**files):
    result = io.BytesIO()
    with ZipFile(result, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return result.getvalue()


class Reports(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(
            patch.dict(
                os.environ, HARBOR_DATA=tmp, HARBOR_MODEL="", WM_1_CLIENT_ID="", WM_2_CLIENT_ID=""
            )
        )
        pending.clear()
        self.client = self.enterContext(
            TestClient(app, base_url="http://localhost", headers={"X-Harbor": "1"})
        )
        self.user = {"name": "店长", "password": secrets.token_hex()}
        self.post("setup", dict(self.user, demo=False, store="店铺A"))
        self.post("stores", dict(name="店铺B"))

    def post(self, path, data, status=200):
        r = self.client.post("/api/" + path, json=data)
        self.assertEqual(r.status_code, status, r.text[:300])
        return r.json()

    def report(self, sid=1, end=DATE):
        r = self.client.get(f"/api/{sid}/report?end={end}&days=1")
        self.assertEqual(r.status_code, 200)
        return r.json()

    def upload(self, k, text, sid=1, status=200, **options):
        return self.post(
            f"{sid}/preview",
            dict(kind=k, content=encoded(text), source="upload", **options),
            status,
        )

    def commit(self, result, sid=1, status=200):
        return self.post(f"{sid}/commit", {"token": result["token"]}, status)

    def catalog(self, sid=1):
        view = self.upload("products", PRODUCTS, sid)["match"]
        result = self.upload("products", PRODUCTS, sid, mapping=view["mapping"])
        self.assertEqual(result["report"]["new_items"], 2)
        self.assertEqual(self.report(sid)["products"], [])
        self.commit(result, sid)

    def test_item_report_daily_totals_window_and_reimport(self):
        self.catalog()
        self.assertEqual(self.report()["products"][0]["price"], 2025)
        self.assertEqual(len(self.report()["matrix"]["groups"][0]["children"]), 2)
        review = self.upload("ads", ADS)["match"]
        self.assertEqual(review["sales"], [7, 8])
        self.assertNotIn("attributed", review["mapping"])
        self.assertEqual(review["mapping"]["campaign"], 1)
        self.upload("ads", ADS, status=400, mapping=review["mapping"])
        mapping = dict(review["mapping"], attributed=7)
        p = self.upload("ads", ADS, mapping=mapping)
        self.assertEqual(p["report"]["window"], "14 天")
        self.assertEqual(p["sample"][0]["campaign"], "0002")
        self.assertEqual(p["report"]["spend"], 100881)
        self.assertEqual(p["report"]["clicks"], 1035)
        self.assertEqual(p["report"]["attributed"], 294520)
        self.assertEqual(self.report()["total"]["spend"], 0)
        self.commit(p)
        self.commit(p, status=400)
        self.commit(self.upload("ads", ADS, mapping=mapping))
        self.assertEqual(self.report()["total"]["spend"], 100881)
        self.assertEqual(self.report()["covered"], 0)
        self.assertEqual(self.report(2)["total"]["spend"], 0)
        self.upload("ads", ADS, status=400, mapping=dict(mapping, attributed=8))
        self.upload("ads", ADS, status=400, mapping=dict(mapping, campaign=2))
        self.post(
            "1/preview",
            dict(
                kind="ads",
                content="day,sku,campaign,term,clicks,spend,attributed\n"
                + DATE
                + ",HB-A,2,A,5,6,7",
            ),
            400,
        )
        self.assertEqual(self.report()["total"]["spend"], 100881)

    def test_changed_spend_invalidates_only_affected_dates_on_commit(self):
        self.catalog()
        m = dict(self.upload("ads", ADS)["match"]["mapping"], attributed=7)
        self.commit(self.upload("ads", ADS, mapping=m))
        self.post("1/coverage", dict(start="2026-01-01", end=DATE, complete=True))
        self.commit(self.upload("ads", ADS, mapping=m))
        self.assertEqual(self.report()["covered"], 1)
        p = self.upload("ads", ADS.replace("6.31", "7.31"), mapping=m)
        self.assertEqual(p["report"]["reset_coverage"], 1)
        self.assertEqual(self.report()["covered"], 1)
        self.commit(p)
        self.assertEqual(self.report()["covered"], 0)
        self.assertEqual(self.report()["priorCovered"], 1)
        self.assertEqual(self.report()["total"]["spend"], 100981)

    def test_single_sheet_excel_zip_and_aliases(self):
        self.catalog()
        rows = [
            ["Item Performance", "Sponsored Search"],
            [
                "Report Date",
                "Seller SKU",
                "Campaign Name",
                "Num Ads Clicked",
                "Spend",
                "Attributed Sales 7d",
                "Extra",
            ],
            [datetime(2026, 1, 2), "HB-A", "January", 41, 0.255, 3.50, "ignored"],
        ]
        xlsx = spreadsheet(rows)
        for raw in (
            xlsx,
            zipped(**{"report.xlsx": xlsx}),
            zipped(
                **{
                    "US.csv": "\n".join(
                        [",".join(rows[1]), "01/02/2026,HB-A,January,41,0.255,3.50,ignored"]
                    )
                }
            ),
        ):
            match = self.upload("ads", raw)["match"]
            p = self.upload("ads", raw, mapping=match["mapping"])
            self.assertEqual(p["report"]["window"], "7 天")
            self.assertEqual(p["sample"][0]["spend"], 26)
            self.assertNotIn("ignored", str(p))
            self.commit(p)
        self.assertEqual(self.report()["total"]["spend"], 26)
        rows[-1][-1] = "=SUM(1+2)"
        self.upload("ads", spreadsheet(rows), status=400)
        self.upload("ads", zipped(**{"a.csv": ADS, "b.csv": ADS}), status=400)
        self.upload("ads", b"PKbroken", status=400)

    def test_automatic_item_mapping_and_explicit_confirmation(self):
        self.commit(
            self.upload(
                "products", "sku,title,price,listing\nHB-A,Lamp,2,PUBLISHED\nHB-B,Blue,4,PUBLISHED"
            )
        )
        m = dict(self.upload("ads", ADS)["match"]["mapping"], attributed=8)
        view = self.upload("ads", ADS, mapping=m)["match"]
        self.assertEqual(view["unmapped"], ["101001", "101002"])
        self.upload("ads", ADS, mapping=m, items={"101001": "WRONG"}, status=400)
        p = self.upload("ads", ADS, mapping=m, items={"101001": "HB-A", "101002": "HB-B"})
        with db.connect() as conn:
            self.assertFalse(conn.execute("SELECT * FROM item_links").fetchone())
        self.commit(p)
        self.assertEqual(self.upload("ads", ADS, mapping=m)["report"]["new_items"], 0)
        self.upload("ads", ADS, mapping=m, items={"101001": "HB-B"}, status=400)
        self.assertEqual(self.report()["total"]["attributed"], 328099)
        self.upload("ads", ADS, 2, mapping=m, status=400)

    def test_bulk_mapping_only_and_cross_shop(self):
        self.catalog()
        self.commit(
            self.upload("products", "sku,title,price,listing\nOther,Bulb,2,PUBLISHED", 2), 2
        )
        file = "SKU\tWalmart Item ID\tStatus\nOther\t101001\tInactive".encode("utf-16")
        view = self.upload("products", file, 2)["match"]
        self.assertTrue(view["links_only"])
        self.commit(self.upload("products", file, 2, links_only=True, mapping=view["mapping"]), 2)
        self.assertEqual(self.report(2)["products"][0]["price"], 200)
        self.assertEqual(self.report(2)["products"][0]["listing"], "PUBLISHED")
        with db.connect() as conn:
            self.assertEqual(
                dict(conn.execute("SELECT store,sku FROM item_links WHERE item='101001'")),
                {1: "HB-A", 2: "Other"},
            )

    def test_bad_inputs_never_change_ad_ledger(self):
        self.catalog()
        m = dict(self.upload("ads", ADS)["match"]["mapping"], attributed=7)
        for text in (
            ADS.replace("01/02/2026", "Annual total"),
            ADS.replace("$1,002.50", "£0.00"),
            ADS.replace("101002,25", "101002,-3"),
            ADS.replace("101002,25", "101002,"),
            ADS.replace("101002,25", "101002,xyz"),
            ADS + "\n" + ADS.splitlines()[1],
            ADS.replace("Item ID", "Purchased Item ID"),
            ADS.replace("Campaign Name", "Email Address"),
            ADS.replace("2026-01-02", "2999-12-12"),
        ):
            self.upload("ads", text, mapping=m, status=400)
        self.upload("ads", ADS, mapping={**m, "item": 10}, status=400)
        self.upload("ads", ADS, mapping={**m, "item": 6}, status=400)
        self.upload("ads", ADS, mapping={k: v for k, v in m.items() if k != "item"}, status=400)
        self.assertEqual(self.report()["total"]["spend"], 0)

    def test_keyword_grain_and_race(self):
        self.catalog()
        raw = (
            "Date,Campaign ID,SKU,Keyword,Clicks,Ad Spend,Total Attributed Sales\n"
            + DATE
            + ",01,HB-A,summer,1,3.10,6.20"
        )
        m = self.upload("ads", raw)["match"]["mapping"]
        p = self.upload("ads", raw, mapping=m)
        self.assertEqual(p["report"]["report"], "itemKeyword")
        self.assertEqual(p["sample"][0]["term"], "summer")
        self.post("1/coverage", dict(start=DATE, end=DATE, complete=False))
        self.commit(p, status=400)
        self.commit(self.upload("ads", raw, mapping=m))
        other = dict(self.upload("ads", ADS)["match"]["mapping"], attributed=7)
        self.upload("ads", ADS, mapping=other, status=400)
        self.assertEqual(self.report()["total"]["spend"], 310)

    def test_independent_reports_never_affect_the_ledger(self):
        for report, columns, values in [
            ("campaign", "", ""),
            ("adGroup", "Ad Group ID,", "100,"),
            ("keyword", "Keyword,", "Travel,"),
        ]:
            raw = f"Date,Campaign Name,{columns}Clicks,Ad Spend,Total Attributed Sales (14 Days)\n{DATE},A,{values}9,12,25"
            choices = self.upload("ads", raw)["match"]
            self.assertTrue(choices["analysis"])
            for _ in range(2):
                p = self.upload("ads", raw, mapping=choices["mapping"], analysis=True)
                self.assertEqual(p["report"]["report"], report)
                self.commit(p)
        data = self.report()
        self.assertEqual(data["covered"], 0)
        self.assertEqual(data["total"]["spend"], 0)
        self.assertEqual(len(data["adViews"]), 3)
        self.assertEqual(data["adViews"]["campaign|14 天"]["rows"][0]["spend"], 1200)
        self.assertEqual(self.report(2)["adViews"], {})
        self.assertEqual(self.report(end="2026-01-01")["adViews"], {})
        self.catalog()
        self.commit(
            self.upload(
                "ads", ADS, mapping=dict(self.upload("ads", ADS)["match"]["mapping"], attributed=7)
            )
        )
        self.assertEqual(self.report()["total"]["spend"], 100881)

    def test_all_time_and_search_term_exports_do_not_require_a_catalog(self):
        # Fictional rows exercise the US headers and two different terms of a single bid.
        item = (
            "Campaign Name,Campaign Id,Ad Group Id,Item Id,SKU Id,Item Name,Impressions,Clicks,Ad Spend,Orders,Total Attributed Sales,Units Sold,Total Attributed Sales (Shipping),Total Add to Cart,Total Product Detail Page Views\n"
            "Spring,51,41,501,D-1,Lamp,3500,40,$14.10,6,78.32,7,50,9,70\n"
            "Spring,51,41,501,D-1,Lamp,200,1,$0.20,0,0,0,0,0,4"
        )
        keyword = (
            "Campaign Name,Campaign Id,Ad Group Id,Item Id,Searched Keyword,Bidded Keyword,Match Type,Impressions,Clicks,Ad Spend,Orders,Total Attributed Sales,Units Sold\n"
            "Spring,51,41,501,lamp for office,lamp,broad,100,8,1,2,3,4\n"
            "Spring,51,41,501,bedside lamp,lamp,broad,100,8,1,2,3,4"
        )
        k = self.upload("ads", keyword)["match"]
        self.assertTrue(k["period"])
        k_preview = self.upload("ads", keyword, mapping=k["mapping"], all_time=True)
        self.assertEqual(k_preview["report"]["unmatched"], 1)
        k_id = self.commit(k_preview)["report_id"]
        self.assertEqual(self.report()["adPeriods"][0]["search_count"], 2)
        route = f"/api/1/ad-periods/{k_id}"
        self.assertEqual(self.client.get(route).json()["unmatched"], 1)
        m = self.upload("ads", item)["match"]
        self.assertTrue(m["period"])
        self.assertEqual(m["mapping"]["sku"], 4)
        self.assertEqual(m["sales"], [10])
        opts = dict(mapping=m["mapping"], all_time=True)
        p = self.upload("ads", item, **opts)
        for field, value in dict(
            report="adItem",
            all_time=True,
            raw=2,
            impressions=3700,
            sku_count=1,
            spend=1430,
            clicks=41,
            attributed=7832,
            cart=9,
            views=74,
            units=7,
            orders=6,
        ).items():
            self.assertEqual(p["report"][field], value)
        self.assertEqual(self.client.get(route).json()["unmatched"], 1)
        item_id = self.commit(p)["report_id"]
        result = self.client.get(route).json()
        self.assertEqual(result["unmatched"], 0)
        self.assertEqual(result["rows"][0]["sku"], "D-1")
        self.assertEqual(result["rows"][1]["term"], "lamp")
        self.assertEqual(result["rows"][1]["search"], "bedside lamp")
        self.assertEqual(result["rows"][1]["match"], "broad")
        self.assertEqual(self.client.get(f"/api/2/ad-periods/{k_id}").status_code, 400)
        self.assertFalse(self.report(2)["adPeriods"])
        replacement = self.upload("ads", item.replace("14.10", "15.10"), **opts)
        self.assertEqual(replacement["report"]["replaced"], 2)
        self.assertEqual(self.commit(replacement)["report_id"], item_id)
        self.assertEqual(self.client.get(f"/api/1/ad-periods/{item_id}").json()["spend"], 1530)
        report = self.report()
        self.assertEqual(len(report["adPeriods"]), 2)
        self.assertFalse(report["products"] or report["terms"] or report["adViews"])
        self.assertEqual(report["total"]["spend"], 0)
        self.assertEqual(report["covered"], 0)
        config = dict(
            end=DATE,
            days=1,
            version=0,
            layout=dict(metrics=[], custom=[], sections=[], ad_reports=[item_id, k_id]),
        )
        self.post("1/brief", config)
        self.assertEqual(self.report()["brief"]["layout"]["ad_reports"], [item_id, k_id])
        self.post("2/brief", config, 400)

    def test_period_and_unknown_date_separation(self):
        raw = "Campaign Id,Item Id,Clicks,Ad Spend,Total Attributed Sales\n22,10001,4,1.29,19.99"
        m = self.upload("ads", raw)["match"]["mapping"]
        for options in [
            {},
            dict(period_start=DATE),
            dict(period_start=DATE, period_end="2026-01-01"),
            dict(period_start=DATE, period_end="2999-01-02"),
            dict(all_time=True, dates_unknown=True),
            dict(period_start=DATE, period_end=DATE, all_time=True),
        ]:
            self.upload("ads", raw, status=400, mapping=m, **options)
        self.upload("ads", raw + "\n" + raw.splitlines()[-1], status=400, mapping=m, all_time=True)
        for options in [
            dict(all_time=True),
            dict(dates_unknown=True),
            dict(period_start="2025-01-01", period_end=DATE, attribution_days="14"),
            dict(period_start="2025-01-01", period_end=DATE, attribution_days="30"),
        ]:
            result = self.upload("ads", raw, mapping=m, **options)
            self.assertEqual(result["report"]["spend"], 129)
            self.commit(result)
        self.assertEqual(len(self.report()["adPeriods"]), 4)
        self.assertFalse(self.report()["adViews"])
        self.assertEqual(self.report()["total"]["spend"], 0)

    def test_calendar_and_attribution_labels(self):
        for label in [
            "Total Attributed Sales 14 Days",
            "attributedSales14days",
            "14 Day Total Attributed Sales ($)",
        ]:
            self.assertEqual(attribution(label), "14 天")
        self.assertIsNone(attribution("Other Attributed Sales (14 Days)"))
        self.assertIsNone(attribution("Direct Attributed Sales"))
        self.assertEqual(day("1/2/2026"), DATE)
        with self.assertRaises(Invalid):
            day("01/02/2026 - 01/05/2026")

    def test_brief_period_privacy_and_concurrent_changes(self):
        f = dict(
            id="sales_cost",
            name="每件广告费",
            op="divide",
            left="spend",
            right="units",
            unit="USD",
            rule="gt",
            threshold="8",
        )
        g = dict(id="launch", name="上新进度", op="note")
        h = dict(id="samples", name="本期寄样", op="number", unit="件")
        config = dict(
            metrics=["profit", "clicks", "available"], sections=["loss"], custom=[f, g, h]
        )
        body = dict(
            end=DATE,
            days=1,
            version=0,
            layout=config,
            entries={"launch": "仅测试\n核对图片", "samples": "12"},
        )
        result = self.post("1/brief", body)
        self.assertEqual(result["version"], 1)
        self.assertEqual(self.report()["brief"]["entries"], body["entries"])
        self.assertEqual(self.report(2)["brief"]["version"], 0)
        tomorrow = (datetime.fromisoformat(DATE) + timedelta(days=1)).date().isoformat()
        other = self.report(end=tomorrow)["brief"]
        self.assertEqual(other["entries"], {})
        self.assertEqual(other["layout"]["custom"][0]["threshold"], "8")
        self.post("1/brief", body, 400)
        self.post("1/brief", dict(body, version=1, end=tomorrow, entries={"samples": "13"}))
        self.assertEqual(self.report()["brief"]["entries"], body["entries"])
        self.assertNotIn("核对图片", str(self.client.get("/api/session").json()))
        self.post("2/brief", dict(body, entries={"launch": "其他"}))
        self.assertEqual(self.report(2)["brief"]["entries"], {"launch": "其他"})
        self.post("logout", {})
        self.post("login", self.user)
        self.assertEqual(self.report()["brief"]["entries"], body["entries"])

    def test_legacy_brief_ignores_retired_metrics_without_data_loss(self):
        layout = dict(
            metrics=["overdue", "sales"],
            sections=["loss"],
            ad_reports=[],
            custom=[dict(id="launch", name="新品计划", op="note")],
        )
        entries = {"launch": "检查库存"}
        with db.connect() as conn:
            conn.execute("INSERT INTO brief_settings VALUES(1,1,?,7)", (json.dumps(layout),))
            conn.execute(
                "INSERT INTO brief_entries VALUES(1,1,?,?,?)", (DATE, DATE, json.dumps(entries))
            )
        brief = self.report()["brief"]
        self.assertEqual(brief["layout"], dict(layout, metrics=["sales"]))
        self.assertEqual(brief["entries"], entries)
        with db.connect() as conn:
            self.assertEqual(
                json.loads(conn.execute("SELECT layout FROM brief_settings").fetchone()[0]), layout
            )
        self.assertEqual(self.post("1/brief", dict(end=DATE, days=1, **brief))["version"], 8)
        with db.connect() as conn:
            single = dict(metrics=["overdue"], sections=[], custom=[], ad_reports=[])
            conn.execute("UPDATE brief_settings SET layout=?", (json.dumps(single),))
        self.assertEqual(self.report()["brief"], dict(layout=None, version=8, entries={}))

    def test_brief_rejects_invalid_operands_and_signed_out_writes(self):
        body = dict(
            end=DATE, days=1, version=0, layout=dict(metrics=["units"], sections=[], custom=[])
        )
        for attributes in [
            {"metrics": ["not-a-metric"]},
            {"metrics": ["overdue"]},
            {"metrics": ["units", "units"]},
            {
                "custom": [
                    dict(id="field1", name="测试", op="percent", left="orders", right="__proto__")
                ]
            },
            {"custom": [dict(id="field1", name="测试", op="number", rule="gt", threshold="bad")]},
        ]:
            self.post("1/brief", dict(body, layout=dict(body["layout"], **attributes)), 400)
        self.post("1/brief", dict(body, entries={"oops": "unsupported"}), 400)
        self.assertIsNone(self.report()["brief"]["layout"])
        self.post("logout", {})
        self.post("1/brief", body, 401)
        self.post("1/connections/advertising", {"action": "check"}, 401)
        self.upload("ads", ADS, status=401)

    def test_advertising_signature_status_and_secrecy(self):
        signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = signing_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()
        consumer = secrets.token_hex()
        token = secrets.token_urlsafe(64)
        batch = dict(
            action="enable",
            advertiser_id="12345678",
            consumer_id=consumer,
            token="Bearer " + token,
            version="2",
            private_key=pem,
        )
        calls = []

        def send(req):
            self.assertEqual(req.method, "GET")
            self.assertEqual(req.url.host, "developer.api.walmart.com")
            self.assertEqual(req.headers["authorization"], "Bearer " + token)
            self.assertEqual(req.headers["wm_consumer.id"], consumer)
            self.assertEqual(req.headers["wm_sec.key_version"], "2")
            ts = req.headers["wm_consumer.intimestamp"]
            signing_key.public_key().verify(
                base64.b64decode(req.headers["wm_sec.auth_signature"]),
                f"{consumer}\n{ts}\n2\n".encode(),
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
            self.assertNotIn(token, str(req.url))
            self.assertNotIn(pem, str(req.headers))
            calls.append(req.url.path)
            if req.url.path.endswith("/latestReportDate"):
                self.assertFalse(req.url.query)
                return httpx.Response(200, json={"latestReportDate": DATE})
            self.assertEqual(req.url.params["advertiserId"], "12345678")
            self.assertTrue(req.url.path.endswith("/campaigns"))
            return httpx.Response(
                200, json=[{"advertiserId": 12345678, "campaignId": 104, "name": "Do not save"}]
            )

        route = "1/connections/advertising"
        with patch.object(httpx.HTTPTransport, "handle_request", side_effect=send):
            status = self.post(route, batch)
            self.assertEqual(status["advertising"]["latest"], DATE)
            self.assertEqual(status["advertising"]["suffix"], "5678")
            self.assertIsNone(status["marketplace"])
            self.assertEqual(len(calls), 1)
            self.post(route, {"action": "check"})
            self.assertEqual(self.post(route, {"action": "verify_advertiser"})["campaigns"], 1)
            self.post("2/connections/advertising", {"action": "check"}, 400)
            self.assertEqual(len(calls), 3)
        before = connections.advertiser(1)
        self.assertIsNotNone(before)
        with patch.object(
            httpx.HTTPTransport, "handle_request", return_value=httpx.Response(403, text=token)
        ):
            failure = self.post(route, batch, 400)
        self.assertIs(connections.advertiser(1), before)
        self.assertIsNone(connections.advertiser(2))
        for value in (token, consumer, "-----BEGIN PRIVATE KEY-----"):
            with self.assertRaises(Invalid):
                connections.protect_text(2, "看看 " + value)
        self.post(
            "1/brief",
            dict(
                end=DATE,
                days=1,
                version=0,
                layout=dict(
                    metrics=["sales"],
                    sections=[],
                    custom=[{"id": "mynote", "name": "note", "op": "note"}],
                ),
                entries={"mynote": token},
            ),
            400,
        )
        with db.connect() as c:
            seen = (
                str(status)
                + str(failure)
                + self.client.get("/api/session").text
                + "\n".join(c.iterdump())
            )
        for private in [consumer, token, pem.splitlines()[3], "Do not save", "12345678"]:
            self.assertNotIn(private, seen)
        self.post(route, {"action": "disconnect"})
        self.assertIsNone(connections.advertiser(1))
        self.post(route, {"action": "check"}, 400)

    def test_invalid_ad_credentials_never_call_upstream(self):
        invalid = dict(
            action="enable",
            advertiser_id="10",
            version="1",
            consumer_id="example",
            token="abc",
            private_key="wrong",
        )
        with patch.object(httpx.HTTPTransport, "handle_request") as transport:
            for bad in [
                {"version": "0"},
                {"advertiser_id": "wrong"},
                {"token": " "},
                {"consumer_id": "not allowed"},
                {},
            ]:
                self.post("1/connections/advertising", dict(invalid, **bad), 400)
            self.post("1/connections/advertising", dict(invalid, host="internal"), 422)
            transport.assert_not_called()
        self.assertIn("developer.api.walmart.com", advertising.ROOT)
