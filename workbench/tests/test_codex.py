"""Subscription authorization, data isolation, consent and offline package verification."""

import hashlib
import io
import json
import os
import secrets
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from codex_fixture import MODEL, URL, simulated_codex
from fastapi.testclient import TestClient
from test_ad_analysis import ADS, END

from harbor import codex_client, codex_install, connections, models, subscriptions
from harbor.app import app
from harbor.imports import Invalid

CODEX = "1/connections/codex"
ENABLE = "1/connections/model"


class SubscriptionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, HARBOR_DATA=str(self.tmp), HARBOR_MODEL=""))
        self.enterContext(simulated_codex())
        self.no_fallback = self.enterContext(
            patch.object(models, "call", side_effect=AssertionError("unexpected API call"))
        )
        self.c = self.enterContext(
            TestClient(
                app, base_url="http://localhost", headers={"X-Harbor": "1"}, follow_redirects=False
            )
        )
        self.owner = {"name": "admin", "password": secrets.token_hex(17)}
        self.post("setup", dict(self.owner, demo=False, store="private-shop"))
        self.post("stores", {"name": "another-shop"})

    def post(self, path, body, status=200):
        r = self.c.post("/api/" + path, json=body)
        self.assertEqual(r.status_code, status, (path, r.text[:150]))
        for secret in (
            "example@fixture.invalid",
            "only-a-test",
            "_session",
            "authUrl",
            self.owner["password"],
        ):
            self.assertNotIn(secret, r.text)
        return r.json()

    def begin(self):
        state = self.post(CODEX, dict(action="login"))
        self.assertEqual(state["state"], "waiting")
        return state["binding"], subscriptions._lookup(1).client

    def login(self):
        binding, client = self.begin()
        client.finish()
        info = self.post(CODEX, {"action": "status"})
        self.assertEqual(info["state"], "authorized")
        self.assertEqual(info["plan"], "Plus")
        self.assertEqual(info["models"], [MODEL, "example-small"])
        return dict(provider="codex", name=MODEL, binding=binding), client

    def enable(self):
        account, client = self.login()
        data = self.post(ENABLE, dict(account, action="enable", confirm_cost=True))
        self.assertEqual(data["model"]["binding"], account["binding"])
        self.assertEqual(client.prompts, [models.PROBE])
        return account, client

    def test_admin_only_and_explicit_install(self):
        self.post(CODEX + "/install", dict(confirm_download=False), 400)
        self.post(
            CODEX + "/install", dict(confirm_download=True, url="https://example.invalid"), 422
        )
        self.post(CODEX, dict(action="login", api_key="not accepted"), 422)
        self.post("99/connections/codex", dict(action="login"), 403)
        self.post("logout", {})
        self.post(CODEX, dict(action="login"), 401)
        self.post(CODEX + "/install", dict(confirm_download=True), 401)
        self.assertEqual(self.c.get("/api/" + CODEX + "/authorize?binding=x").status_code, 401)

    def test_scoped_login_and_cancel(self):
        binding, client = self.begin()
        self.post("2/connections/codex", dict(action="login"), 400)
        handoff = "/api/" + CODEX + "/authorize?binding=" + binding
        r = self.c.get(handoff)
        self.assertEqual(r.status_code, 303)
        self.assertEqual(r.headers["location"], URL)
        self.assertEqual(r.headers["referrer-policy"], "no-referrer")
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertEqual(self.c.get(handoff + "x").status_code, 400)
        self.assertEqual(self.c.get(handoff.replace("/1/", "/2/")).status_code, 400)
        self.post("2/connections/codex", dict(action="cancel", binding=binding), 400)
        self.assertTrue(client.alive)
        self.post(CODEX, dict(action="cancel", binding=binding))
        self.assertFalse(client.alive)
        self.assertEqual(self.c.get(handoff).status_code, 400)

    def test_refuse_failed_login_or_api_key_account(self):
        for success in (False, True):
            _, client = self.begin()
            client.api = "apiKey"
            client.finish(success=success)
            self.post(CODEX, dict(action="status"), 400)
            self.assertFalse(client.alive)
            self.assertFalse(client.prompts)
        self.no_fallback.assert_not_called()

    def test_callback_port_busy_and_harbor_expiration(self):
        with patch.object(codex_client.socket, "socket", side_effect=OSError):
            with self.assertRaisesRegex(Invalid, "1455"):
                codex_client.Client._check_callback_port()
        _, client = self.enable()
        login = subscriptions._lookup(1)
        self.assertLessEqual(login.timer.interval, 12 * 3600)
        timer = login.timer
        timer.cancel()
        timer.function()
        self.assertFalse(client.alive)
        self.assertIsNone(connections.model(1))

    def test_changing_password_ends_subscription(self):
        _, client = self.enable()
        self.post("password", dict(old=self.owner["password"], new=secrets.token_hex(18)))
        self.assertFalse(client.alive)
        self.assertIsNone(connections.model(1))
        self.assertNotIn("expires", self.c.get("/api/session").json()["user"])

    def test_test_consent_and_choice_are_mandatory(self):
        account, client = self.login()
        change = dict(account, action="enable", confirm_cost=True)
        for wrong in [
            dict(confirm_cost=False),
            dict(name="other"),
            dict(api_key="ignore"),
            dict(binding="zzz"),
        ]:
            self.post(ENABLE, dict(change, **wrong), 400)
        self.post("2/connections/model", change, 400)
        self.post("1/connections/models", dict(provider="codex", api_key="not allowed"), 400)
        self.assertFalse(client.prompts)
        self.assertIsNone(connections.model(1))
        self.no_fallback.assert_not_called()

    def test_quota_error_or_failed_test_does_not_replace_working_provider(self):
        old = connections.Model("ollama", "previous")
        connections.set_model(1, old)
        account, client = self.login()
        client.error = {"message": "usage_limit_reached example@fixture.invalid"}
        failure = self.post(ENABLE, dict(account, action="enable", confirm_cost=True), 400)
        self.assertIn("用量", failure["detail"])
        self.assertEqual(connections.model(1), old)
        self.no_fallback.assert_not_called()

    def test_switch_back_to_local_and_exit(self):
        account, client = self.enable()
        self.post(CODEX, dict(action="cancel", binding=account["binding"]), 400)
        with patch.object(models, "generate", return_value="OK"):
            self.post(ENABLE, dict(provider="ollama", action="enable", name="local"))
        self.assertFalse(client.alive)
        self.assertEqual(connections.model(1).provider, "ollama")
        _, pending = self.begin()
        self.post("logout", {})
        self.assertFalse(pending.alive)

    def test_wrong_session_never_reuses_another_sessions_account(self):
        account, client = self.enable()
        original = self.c.cookies["harbor_session"]
        self.c.cookies.clear()
        self.post("login", self.owner)
        s = self.c.get("/api/session").json()
        self.assertIsNone(s["stores"][0]["model"])
        self.assertEqual(self.post(CODEX, dict(action="status"))["state"], "elsewhere")
        self.post(ENABLE, dict(account, action="check", confirm_cost=True), 400)
        self.post(ENABLE, dict(account, action="disconnect"), 400)
        self.post("1/ask", dict(account, question="test", days=3, end=END, confirm_cloud=True), 400)
        self.post("logout", {})
        self.assertTrue(client.alive)
        self.c.cookies.set("harbor_session", original)
        self.post("logout", {})
        self.assertFalse(client.alive)
        self.assertEqual(client.prompts, [models.PROBE])

    def test_brief_and_account_change(self):
        account, client = self.enable()
        body = dict(account, question="分析库存", days=3, end=END, details=True)
        self.post("1/ask", body, 400)
        self.post("1/ask", dict(body, binding="stale", confirm_cloud=True), 400)
        self.post("2/ask", dict(body, confirm_cloud=True), 400)
        reply = self.post("1/ask", dict(body, confirm_cloud=True))
        self.assertIn("简报示例", reply["answer"])
        self.assertNotIn("private-shop", client.prompts[-1])
        client.account["email"] = "changed@fixture.invalid"
        self.post("1/ask", dict(body, confirm_cloud=True), 400)
        self.assertFalse(client.alive)
        self.assertEqual(len(client.prompts), 2)
        self.assertIsNone(self.c.get("/api/session").json()["stores"][0]["model"])

    def test_ads_and_memory_with_no_conversation_replay_after_reconnect(self):
        account, client = self.enable()
        for kind, content in [
            ("products", "sku,title,price,listing\nsecret-product,private-title,40,PUBLISHED"),
            ("ads", ADS),
        ]:
            batch = self.post("1/preview", dict(kind=kind, content=content))
            self.post("1/commit", dict(token=batch["token"]))
        for i, text in enumerate(("新品先观察 14 天", "库存不足仅在本机看")):
            memory = self.post(
                "1/ad-memory",
                dict(action="add", version=i, rule=dict(text=text, local_only=bool(i))),
            )
        ids = [r["id"] for r in memory["items"]]
        report = self.c.get(f"/api/1/report?end={END}&days=3").json()
        body = dict(
            account,
            days=3,
            end=END,
            revision=report["adRevision"],
            scope="ledger",
            level="template",
            window="未注明",
            dimension="sku",
            keys=[["secret-product", ""]],
            confirm_cloud=True,
            memory_ids=ids[:1],
            **report["adGoals"],
        )
        self.post("1/ad-analysis", dict(body, confirm_cloud=False), 400)
        self.post("1/ad-analysis", dict(body, memory_ids=ids), 400)
        self.assertEqual(client.prompts, [models.PROBE])
        first = self.post("1/ad-analysis", body)
        self.assertIn("已应用本店规则", first["answer"])
        follow = dict(body, question="解释 A01", conversation=first["conversation"])
        self.post("1/ad-analysis", dict(follow, confirm_cloud=False), 400)
        second = self.post("1/ad-analysis", follow)
        self.assertIn("追问示例", second["answer"])
        self.assertIn("首次解读及近期问答", client.prompts[-1])
        self.assertIn("新品先观察 14 天", client.prompts[-1])
        for private in (
            "库存不足仅在本机看",
            "secret-product",
            "private-title",
            "private-shop",
            "private-campaign",
            account["binding"],
        ):
            self.assertNotIn(private, client.prompts[-1])
        self.assertEqual(len(set(client.threads)), 3)
        self.post(ENABLE, dict(account, action="disconnect"))
        self.assertFalse(client.alive)
        fresh, other = self.enable()
        self.post("1/ad-analysis", follow, 400)
        self.post("1/ad-analysis", dict(follow, **fresh), 400)
        self.assertEqual(other.prompts, [models.PROBE])
        self.no_fallback.assert_not_called()

    def test_no_tool_calls_or_non_read_only_runs(self):
        account, client = self.login()
        client.read_only = False
        self.post(ENABLE, dict(account, action="enable", confirm_cost=True), 400)
        self.assertFalse(client.prompts)
        self.assertFalse(client.alive)
        account, client = self.login()
        client.item_kind = "commandExecution"
        self.post(ENABLE, dict(account, action="enable", confirm_cost=True), 400)
        self.assertFalse(client.alive)

    def test_oauth_url_and_subprocess_environment(self):
        self.assertEqual(codex_client._login_url(URL), URL)
        for url in [
            URL.replace("https", "http"),
            URL.replace(".com/", ".com.invalid/"),
            URL.replace("auth.openai.com", "auth.openai.com@evil.invalid"),
            URL.replace("1455", "8050"),
            URL.replace("code_challenge", "bad"),
            "file:///tmp",
        ]:
            with self.assertRaises(Invalid):
                codex_client._login_url(url)
        with patch.dict(
            os.environ,
            OPENAI_API_KEY="old-key",
            WM_1_CLIENT_SECRET="local-only",
            CODEX_HOME="/do-not-use",
            HARBOR_MODEL="other",
        ):
            env = codex_client._environment(self.tmp)
        self.assertNotIn("WM_1_CLIENT_SECRET", env)
        self.assertNotIn("OPENAI_API_KEY", env)
        self.assertEqual(env["CODEX_HOME"], str(self.tmp / "codex"))
        self.assertNotIn("/do-not-use", env.values())


class InstallTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, HARBOR_DATA=home))
        self.enterContext(patch.object(codex_install, "target", return_value="fixture"))
        self.program = b"fixture data"
        stream = io.BytesIO()
        member = "package/vendor/fixture/bin/codex"
        with tarfile.open(fileobj=stream, mode="w:gz") as archive:
            info = tarfile.TarInfo(member)
            info.size = len(self.program)
            archive.addfile(info, io.BytesIO(self.program))
        self.payload = stream.getvalue()
        package = codex_install.Package(
            len(self.payload),
            hashlib.sha256(self.payload).hexdigest(),
            member,
            hashlib.sha256(self.program).hexdigest(),
            len(self.program),
        )
        self.enterContext(patch.dict(codex_install._PACKAGES, fixture=package))

    def run_install(self, payload):
        from contextlib import nullcontext

        with patch.object(
            httpx, "stream", return_value=nullcontext(httpx.Response(200, content=payload))
        ) as download:
            events = [json.loads(e) for e in codex_install.install()]
        self.assertFalse(download.call_args.kwargs["follow_redirects"])
        self.assertTrue(
            download.call_args.args[1].startswith("https://registry.npmjs.org/@openai/codex/")
        )
        return events[-1]["status"]

    def test_validated_atomic_install_and_binary_check(self):
        self.assertEqual(self.run_install(self.payload), "success")
        dest = codex_install.verified_binary()
        self.assertEqual(dest.read_bytes(), self.program)
        self.assertEqual(self.run_install(self.payload[:-1]), "error")
        self.assertEqual(dest.read_bytes(), self.program)
        dest.write_bytes(b"x" * len(self.program))
        with self.assertRaises(Invalid):
            codex_install.verified_binary()

    def test_invalid_checksum_or_truncated_payload(self):
        for blob in [self.payload + b"X", self.payload[:-1], b"x" * len(self.payload)]:
            self.assertEqual(self.run_install(blob), "error")
        self.assertFalse(codex_install.binary().exists())
