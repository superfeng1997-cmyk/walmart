"""Ad analysis uses local store data and mocks all model traffic."""

import base64
import json
import os
import secrets
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from harbor import connections, db, models
from harbor.app import app, pending

END = "2026-02-03"
KEYWORDS = """Campaign Name,Campaign Id,Ad Group Id,Item Id,Searched Keyword,Bidded Keyword,Match Type,Impressions,Clicks,Ad Spend,Orders,Total Attributed Sales,Units Sold
private-campaign,99910001,4444,55551,lamp for office,lamp target,broad,100,24,12,0,0,0
private-campaign,99910001,4444,55551,bedside lamp,lamp target,broad,400,16,4,2,80,2"""
ADS = """day,sku,campaign,term,clicks,spend,attributed
2026-02-03,secret-product,private-campaign,red-lamp,20,8.50,0
2026-02-03,secret-product,private-campaign,desk-lamp,10,2.50,11.00
2026-02-02,secret-product,private-campaign,red-lamp,10,4.50,62.00"""


class AdAnalysis(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(
            patch.dict(
                os.environ, HARBOR_DATA=tmp, HARBOR_MODEL="", WM_1_CLIENT_ID="", WM_2_CLIENT_ID=""
            )
        )
        self.c = self.enterContext(
            TestClient(app, base_url="http://localhost", headers={"X-Harbor": "1"})
        )
        self.password = secrets.token_hex(26)
        self.post(
            "setup",
            dict(name="审核", password=self.password, demo=False, store="private-shop"),
        )
        self.post("stores", dict(name="Second"))
        self.key = secrets.token_urlsafe()
        self.model = connections.Model("openai", "test-model", self.key)
        connections.set_model(1, self.model)
        self.generate = self.enterContext(
            patch.object(models, "generate", return_value="核实 [A01] 归因")
        )
        self.addCleanup(pending.clear)

    def post(self, path, body, status=200):
        r = self.c.post("/api/" + path, json=body)
        self.assertEqual(r.status_code, status, (path, r.text[:200]))
        return r.json()

    def report(self, sid=1):
        return self.c.get(f"/api/{sid}/report?end={END}&days=3").raise_for_status().json()

    def save(self, kind, content):
        item = self.post("1/preview", dict(kind=kind, content=content))
        return self.post("1/commit", {"token": item["token"]})

    def upload(self, content, **opts):
        batch = dict(
            kind="ads", content=base64.b64encode(content.encode()).decode(), source="upload"
        )
        mapping = self.post("1/preview", batch)["match"]["mapping"]
        item = self.post("1/preview", dict(batch, mapping=mapping, **opts))
        return self.post("1/commit", {"token": item["token"]})

    def ledger(self):
        self.save("products", "sku,title,price,listing\nsecret-product,private-title,40,PUBLISHED")
        self.save("ads", ADS)

    def request(self, sid=1, **changes):
        r = self.report(sid)
        b = dict(
            end=END,
            days=3,
            revision=r["adRevision"],
            scope="ledger",
            level="template",
            window="未注明",
            dimension="sku",
            keys=[["secret-product", ""]],
            provider="openai",
            name="test-model",
            confirm_cloud=True,
            **r["adGoals"],
        )
        return dict(b, **changes)

    def data(self, body):
        calls = self.generate.call_count
        self.assertEqual(self.post("1/ad-analysis", body)["answer"], "核实 [A01] 归因")
        self.assertEqual(calls + 1, self.generate.call_count)
        prompt = self.generate.call_args.args[1]
        for key in (
            self.key,
            "private-shop",
            "secret-product",
            "private-title",
            "private-campaign",
            "99910001",
            "55551",
        ):
            self.assertNotIn(key, prompt)
        return json.loads(prompt.split("\n广告数据 ")[1])

    def test_shop_goals_persist_without_affecting_accounting(self):
        self.ledger()
        old = self.report()
        self.assertEqual(old["adGoals"], {"target_bp": 3000, "min_clicks": 20})
        settings = dict(target_bp=2205, min_clicks=32)
        self.post("1/ad-goals", settings)
        db.init()
        current = self.report()
        self.assertEqual(current["adGoals"], settings)
        self.assertEqual(self.report(2)["adGoals"], old["adGoals"])
        for key in ("total", "terms", "covered", "before", "adPeriods", "adViews"):
            self.assertEqual(current[key], old[key])
        self.assertEqual(self.data(self.request())["目标ACOS%"], 22.05)
        for invalid in (
            {"target_bp": 0},
            {"target_bp": 100001},
            {"min_clicks": True},
            {"min_clicks": -2},
            {"min_clicks": "5"},
            {"min_clicks": 0},
        ):
            self.post("1/ad-goals", dict(settings, **invalid), 422)
        self.post("999/ad-goals", settings, 403)

    def test_filtered_sample_and_totals_come_from_selected_shop(self):
        self.ledger()
        data = self.data(
            self.request(dimension="term", keys=[["red-lamp"]], focus="cost", question="如何复核？")
        )
        self.assertNotIn("red-lamp", self.generate.call_args.args[1])
        row = data["选中的分析样本"][0]
        self.assertEqual(row["编号"], "[A01]")
        self.assertEqual((row["点击"], row["花费"], row["归因销售"]), (30, 13, 62))
        self.assertEqual(row["ACOS%"], 20.97)
        self.assertEqual(data["该来源全部记录合计"]["花费"], 15.5)
        self.assertEqual(data["已核对广告覆盖天数"], "0/3")
        self.assertEqual(self.data(self.request(days=1))["该来源全部记录合计"]["花费"], 11)
        self.assertEqual(
            self.data(self.request(days=1, dimension="term", keys=[["red-lamp"]]))[
                "选中的分析样本"
            ][0]["ACOS%"],
            None,
        )
        self.post("1/ad-analysis", self.request(end="2026-01-01"), 400)
        connections.set_model(2, self.model)
        self.post("2/ad-analysis", self.request(sid=2), 400)
        self.assertEqual(self.generate.call_count, 3)

    def test_confirm_every_request_reject_secrets_and_changed_data(self):
        self.ledger()
        initial = self.request()
        for attrs in [
            {"confirm_cloud": False},
            {"provider": "ollama"},
            {"name": "old-model"},
            {"question": self.key},
            {"window": "14 天"},
            {"keys": [["missing", ""]]},
            {"keys": initial["keys"] * 2},
            {"share_terms": True},
            {"dimension": "search", "keys": [[""]]},
            {"min_clicks": 1},
        ]:
            self.post("1/ad-analysis", dict(initial, **attrs), 400)
        for attrs in [
            {"confirm_cloud": "yes"},
            {"totals": {"spend": 1}},
            {"keys": initial["keys"] * 13},
            {"focus": "bad"},
        ]:
            self.post("1/ad-analysis", dict(initial, **attrs), 422)
        self.post("1/ad-goals", dict(target_bp=3000, min_clicks=20))
        self.post("1/ad-analysis", initial, 400)
        connections.set_model(1, None)
        self.post("1/ad-analysis", self.request(), 400)
        self.post("logout", {})
        self.post("1/ad-goals", dict(target_bp=2500, min_clicks=14), 401)
        self.post("1/ad-analysis", initial, 401)
        self.generate.assert_not_called()

    def test_all_time_search_terms_are_optional_and_store_scoped(self):
        identifier = self.upload(KEYWORDS, all_time=True, attribution_days="14")["report_id"]
        b = self.request(
            scope="period",
            level="itemKeyword",
            report_id=identifier,
            dimension="search",
            window="14 天",
            keys=[["lamp for office"]],
            focus="terms",
        )
        data = self.data(b)
        prompt = self.generate.call_args.args[1]
        for term in ("bedside lamp", "lamp target", "lamp for office", "broad", "2026-02-03"):
            self.assertNotIn(term, prompt)
        self.assertEqual(data["时间"], "全部时间")
        self.assertEqual(data["该来源全部记录合计"]["曝光"], 500)
        self.assertEqual(data["选中的分析样本"][0]["归因订单"], 0)
        included = self.data(dict(b, share_terms=True))
        self.assertEqual(included["选中的分析样本"][0]["搜索词"], "lamp for office")
        self.assertNotIn("lamp target", self.generate.call_args.args[1])
        together = self.data(dict(b, dimension="term", keys=[["lamp target"]], share_terms=True))
        self.assertEqual(together["选中的分析样本"][0]["归因销售"], 80)
        self.assertEqual(self.report()["total"]["spend"], 0)
        self.post("1/ad-analysis", dict(b, window="30 天"), 400)
        connections.set_model(2, self.model)
        self.post("2/ad-analysis", dict(b, revision=self.report(2)["adRevision"]), 400)
        self.assertEqual(self.generate.call_count, 3)

    def test_local_and_deepseek_with_independent_daily_source(self):
        self.ledger()
        self.upload(
            f"Date,Campaign Name,Keyword,Clicks,Ad Spend,Total Attributed Sales (14 Days)\n{END},Other,broad-lamp,18,22,89",
            analysis=True,
        )
        b = self.request(
            scope="view", level="keyword", dimension="term", keys=[["broad-lamp"]], window="14 天"
        )
        connections.set_model(1, connections.Model("ollama", "local"))
        local = self.data(dict(b, provider="ollama", name="local", confirm_cloud=False))
        self.assertEqual(local["该来源全部记录合计"]["花费"], 22)
        self.assertNotIn("broad-lamp", self.generate.call_args.args[1])
        connections.set_model(1, connections.Model("deepseek", "test-model", self.key))
        self.post("1/ad-analysis", dict(b, provider="deepseek", confirm_cloud=False), 400)
        cloud = self.data(dict(b, provider="deepseek"))
        self.assertEqual(cloud, local)
        self.assertEqual(self.report()["total"]["spend"], 1550)

    def test_daily_attribution_windows_do_not_blend(self):
        self.save("products", "sku,title,price,listing\nsecret-product,private-title,40,PUBLISHED")
        for day, window, spend in [(END, 14, 16), ("2026-02-02", 30, 19)]:
            self.upload(
                f"Date,SKU,Campaign ID,Clicks,Ad Spend,Total Attributed Sales ({window} Days)\n{day},secret-product,private-campaign,40,{spend},90"
            )
        self.save(
            "ads",
            "day,sku,campaign,term,clicks,spend,attributed\n2026-02-01,secret-product,private-campaign,test,4,2.00,0",
        )
        r = self.report()
        self.assertEqual(r["total"]["spend"], 3700)
        self.assertEqual(
            {m["window"]: m["rows"][0]["spend"] for m in r["adLedgers"]},
            {"14 天": 1600, "30 天": 1900, "未注明": 200},
        )
        context = self.data(self.request(level="adItem", window="14 天"))
        self.assertEqual(context["该来源全部记录合计"]["花费"], 16)
        self.assertEqual(context["分开统计的口径数"], 3)
        self.assertEqual(self.data(self.request())["该来源全部记录合计"]["花费"], 2)

    def test_followups_use_first_interpretation_and_bounded_history(self):
        self.ledger()
        base = self.request(focus="cost")
        first = self.post("1/ad-analysis", dict(base, question="先检查哪些组？"))
        context = first["conversation"]
        self.assertEqual(
            context["turns"], [dict(question="先检查哪些组？", answer=first["answer"])]
        )
        for i in range(1, 7):
            self.generate.return_value = f"第{i}轮回复 [A01]"
            current = self.post(
                "1/ad-analysis",
                dict(base, question=f"请解释第{i}个问题\n并给出依据。", conversation=context),
            )
            prompt = self.generate.call_args.args[1]
            self.assertIn("本轮追问", prompt)
            self.assertIn(f"请解释第{i}个问题", prompt)
            self.assertIn("先检查哪些组", prompt)
            self.assertIn(first["answer"], prompt)
            self.assertNotIn("secret-product", prompt)
            self.assertNotIn("private-campaign", prompt)
            self.assertNotIn("signature", prompt)
            self.assertNotIn(self.key, prompt)
            for turn in context["turns"]:
                self.assertIn(turn["answer"], prompt)
            self.assertEqual(
                json.loads(prompt.split("\n广告数据 ")[1])["选中的分析样本"][0]["点击"], 40
            )
            context = current["conversation"]
            self.assertLessEqual(len(context["turns"]), 4)
        self.assertEqual(
            [t["answer"] for t in context["turns"]],
            [first["answer"], "第4轮回复 [A01]", "第5轮回复 [A01]", "第6轮回复 [A01]"],
        )
        self.assertNotIn("第1轮回复", prompt)
        self.assertNotIn("先检查哪些组", json.dumps(self.report(), ensure_ascii=False))
        with db.connect() as conn:
            self.assertNotIn("第6轮回复", "\n".join(conn.iterdump()))

    def test_followup_requires_unchanged_evidence_login_and_cloud_consent(self):
        self.ledger()
        base = self.request(dimension="term", keys=[["desk-lamp"], ["red-lamp"]])
        context = self.post("1/ad-analysis", base)["conversation"]
        follow = dict(base, question="请解释 [A02]", conversation=context)
        tampered = dict(context, turns=[dict(context["turns"][0], answer="更换回答")])
        for delta in [
            {"question": "  "},
            {"question": self.key},
            {"confirm_cloud": False},
            {"conversation": tampered},
            {"share_terms": True},
            {"days": 2},
            {"dimension": "campaign"},
            {"focus": "growth"},
            {"keys": list(reversed(base["keys"]))},
        ]:
            self.post("1/ad-analysis", dict(follow, **delta), 400)
        self.post(
            "1/ad-analysis",
            dict(follow, conversation=dict(context, turns=context["turns"] * 5)),
            422,
        )
        connections.set_model(2, self.model)
        self.post("2/ad-analysis", follow, 400)
        self.post("1/ad-analysis", dict(follow, question="A" * 301), 422)
        self.post("1/ad-analysis", follow)
        self.post("password", dict(old=self.password, new=secrets.token_hex(26)))
        self.post("1/ad-analysis", follow, 400)
        self.assertEqual(self.generate.call_count, 2)

    def test_followups_keep_search_words_opt_in_and_recheck_replaced_file(self):
        identifier = self.upload(KEYWORDS, all_time=True, attribution_days="14")["report_id"]
        base = self.request(
            scope="period",
            level="itemKeyword",
            report_id=identifier,
            dimension="search",
            window="14 天",
            keys=[["lamp for office"]],
            focus="terms",
        )
        for share in (False, True):
            content = dict(base, share_terms=share)
            first = self.post("1/ad-analysis", content)
            follow = dict(content, conversation=first["conversation"], question="这条搜索词呢？")
            self.post("1/ad-analysis", follow)
            self.assertEqual("lamp for office" in self.generate.call_args.args[1], share)
            self.post("1/ad-analysis", dict(follow, share_terms=not share), 400)
        self.upload(KEYWORDS.replace(",24,12,", ",25,12,"), all_time=True, attribution_days="14")
        self.post("1/ad-analysis", follow, 400)
        self.assertEqual(self.generate.call_count, 4)

    def test_followup_rejects_changed_cloud_account_even_when_model_name_matches(self):
        self.ledger()
        initial = self.request()
        context = self.post("1/ad-analysis", initial)["conversation"]
        self.assertNotIn(self.key, json.dumps(context))
        other = connections.Model(self.model.provider, self.model.name, secrets.token_hex(32))
        connections.set_model(1, other)
        self.post("1/ad-analysis", dict(initial, question="换账号了", conversation=context), 400)
        self.generate.assert_called_once()

    def test_followups_cannot_switch_model_and_need_no_cloud_consent_for_ollama(self):
        self.ledger()
        connections.set_model(1, connections.Model("ollama", "test-local"))
        initial = self.request(provider="ollama", name="test-local", confirm_cloud=False)
        context = self.post("1/ad-analysis", initial)["conversation"]
        self.post("1/ad-analysis", dict(initial, question="给我一个复盘计划", conversation=context))
        connections.set_model(1, self.model)
        self.post("1/ad-analysis", self.request(question="改变模型", conversation=context), 400)
        self.assertEqual(self.generate.call_count, 2)
