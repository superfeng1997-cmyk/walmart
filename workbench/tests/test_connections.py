"""No external network or real credentials. Exercise actual serializers and HTTP requests."""

import json
import os
import secrets
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from harbor import connections, db, models
from harbor.app import app
from harbor.marketplace import Marketplace


class Settings(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(
            patch.dict(
                os.environ, HARBOR_DATA=tmp, HARBOR_MODEL="", WM_1_CLIENT_ID="", WM_2_CLIENT_ID=""
            )
        )
        self.client = self.enterContext(
            TestClient(app, base_url="http://localhost", headers={"X-Harbor": "1"})
        )
        self.post(
            "setup", dict(name="Admin", password=secrets.token_hex(), demo=False, store="Shop")
        )
        self.post("stores", {"name": "B"})
        self.key = secrets.token_hex()
        self.cid = secrets.token_hex()
        self.token = secrets.token_hex()
        self.upstream = self.enterContext(patch.object(httpx.HTTPTransport, "handle_request"))
        self.upstream.side_effect = self.send
        self.seen = []
        self.market = dict(action="enable", client_id=self.cid, client_secret=self.key)
        self.cloud = dict(
            action="enable",
            api_key=self.key,
            provider="openai",
            name="test-model",
            confirm_cost=True,
        )
        self.query = dict(question="比较本期销售", days=7, end=db.today().isoformat())
        self.ollama = dict(action="enable", name="test:3b", provider="ollama")

    def safe(self, text):
        for private in [self.key, self.cid, self.token]:
            self.assertNotIn(private, text)

    def post(self, path, body, code=200):
        r = self.client.post("/api/" + path, json=body)
        if hasattr(self, "key"):
            self.safe(r.text)
        self.assertEqual(r.status_code, code, r.text[:160])
        return r.json()

    def status(self):
        text = self.client.get("/api/session").text
        self.safe(text)
        return json.loads(text)["stores"]

    def send(self, request):
        self.seen.append(request)
        url = str(request.url)
        if url == "https://marketplace.walmartapis.com/v3/token":
            self.assertEqual(request.method, "POST")
            return httpx.Response(200, json={"access_token": self.token})
        if url.startswith("https://marketplace.walmartapis.com/v3/items?"):
            self.assertEqual(request.headers["wm_sec.access_token"], self.token)
            return httpx.Response(
                200,
                json={
                    "ItemResponse": [
                        dict(
                            sku="SKU-X",
                            productName="Chair",
                            price={"amount": "2", "currency": "USD"},
                        )
                    ]
                },
            )
        if url == "http://127.0.0.1:11434/api/tags":
            self.assertNotIn("Authorization", request.headers)
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": "test:3b"},
                        {"name": "test:cloud"},
                        {"name": "private", "remote_host": "other"},
                    ]
                },
            )
        if url == "http://127.0.0.1:11434/api/generate":
            self.assertNotIn("Authorization", request.headers)
            return httpx.Response(200, json={"response": "本机 OK"})
        self.assertEqual(request.headers["Authorization"], "Bearer " + self.key)
        if url == "https://api.openai.com/v1/models":
            return httpx.Response(200, json={"data": [{"id": "test-model"}]})
        if url == "https://api.openai.com/v1/responses":
            return httpx.Response(
                200,
                json={
                    "output": [
                        {
                            "type": "message",
                            "content": [{"type": "output_text", "text": "建议查看 [P01]"}],
                        }
                    ]
                },
            )
        if url == "https://api.deepseek.com/chat/completions":
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
        self.fail("Unexpected destination")

    def test_token_only_then_preview_isolated(self):
        state = self.post("1/connections/marketplace", self.market)
        self.assertTrue(state["ready"] and state["marketplace"]["verified"])
        self.assertEqual(len(self.seen), 1)
        self.assertEqual([x["ready"] for x in self.status()], [True, False])
        self.assertFalse(self.client.get("/api/1/report").json()["products"])
        self.assertEqual(Marketplace(1).fetch("products", 7)[0]["sku"], "SKU-X")
        self.post("1/connections/marketplace", {"action": "check"})
        self.post("1/connections/marketplace", {"action": "disconnect"})
        self.assertFalse(self.status()[0]["ready"])
        self.post("1/connections/marketplace", {"action": "check"}, 400)

    def test_rejected_change_keeps_previous_and_hides_error_body(self):
        self.post("1/connections/marketplace", self.market)
        before = connections.seller(1)
        self.upstream.side_effect = None
        self.upstream.return_value = httpx.Response(401, text=self.key)
        self.post("1/connections/marketplace", dict(self.market, client_id="replacement"), 400)
        self.assertIs(connections.seller(1), before)
        self.post("1/connections/model", self.cloud, 400)
        self.assertIsNone(self.status()[0]["model"])
        self.post("1/connections/model", dict(self.cloud, provider="custom-url"), 422)
        self.post("1/connections/marketplace", dict(self.market, base_url=self.key), 422)
        self.post("1/connections/marketplace", dict(self.market, client_secret=""), 400)
        self.assertEqual(self.upstream.call_count, 3)

    def test_probe_and_enable_ollama(self):
        self.assertEqual(self.post("1/connections/models", {})["models"], ["test:3b"])
        self.post("1/connections/model", dict(self.ollama, name="missing"), 400)
        self.post("1/connections/model", dict(self.ollama, name="test:cloud"), 400)
        status = self.post("1/connections/model", self.ollama)
        self.assertEqual(status["model"]["name"], "test:3b")
        self.assertEqual(json.loads(self.seen[-1].content)["prompt"], models.PROBE)
        self.assertEqual(self.post("1/ask", self.query)["answer"], "本机 OK")
        self.post("2/ask", self.query, 400)
        self.post("1/connections/model", {"action": "disconnect"})
        self.post("1/ask", self.query, 400)

    def test_cloud_confirmation_and_scope(self):
        with db.connect() as c:
            c.execute(
                "INSERT INTO products(store,sku,title) VALUES(1,'SECRET-SKU','Private title')"
            )
        self.post("1/connections/model", dict(self.cloud, confirm_cost=False), 400)
        self.assertEqual(len(self.seen), 0)
        self.post("1/connections/model", self.cloud)
        self.assertEqual(json.loads(self.seen[-1].content)["input"], models.PROBE)
        self.assertEqual(
            self.post("1/connections/models", dict(provider="openai"))["models"], ["test-model"]
        )
        self.post("1/connections/models", dict(provider="deepseek"), 400)
        self.post("1/ask", self.query, 400)
        ask = dict(self.query, provider="openai", name="test-model")
        self.post("1/ask", ask, 400)
        self.post("1/ask", dict(ask, confirm_cloud=True, name="stale-model"), 400)
        self.assertEqual(len(self.seen), 2)
        self.post("1/ask", dict(ask, confirm_cloud=True))
        body = json.loads(self.seen[-1].content)
        self.assertFalse(body["store"])
        self.assertNotIn("[P01]", body["input"])
        response = self.post("1/ask", dict(ask, confirm_cloud=True, details=True))
        self.assertIn("SECRET-SKU", response["answer"])
        prompt = json.loads(self.seen[-1].content)["input"]
        self.assertNotIn("SECRET-SKU", prompt)
        self.assertNotIn("Private title", prompt)
        self.assertIn("[P01]", prompt)
        self.post("2/connections/model", dict(self.cloud, provider="deepseek"))
        self.assertEqual([s["model"]["provider"] for s in self.status()], ["openai", "deepseek"])
        self.assertEqual(
            self.post("2/ask", dict(ask, provider="deepseek", confirm_cloud=True))["answer"], "OK"
        )
        self.safe(self.client.get("/api/1/report").text)
        with db.connect() as c:
            self.safe("\n".join(c.iterdump()))

    def test_no_cross_shop_key_reuse_or_secret_in_question(self):
        self.post("1/connections/model", self.cloud)
        missing = dict(self.cloud, api_key="", name="new-model")
        self.post("2/connections/model", missing, 400)
        self.post("1/connections/model", dict(missing, provider="deepseek"), 400)
        self.assertEqual(len(self.seen), 1)
        self.post("1/connections/model", missing)
        self.post("1/connections/marketplace", self.market)
        for secret in (self.key, self.cid):
            self.post(
                "1/ask",
                dict(
                    self.query,
                    name="new-model",
                    provider="openai",
                    confirm_cloud=True,
                    question="帮我看看 " + secret,
                ),
                400,
            )
        self.assertEqual(len(self.seen), 3)

    def test_restricted_role_cannot_configure_or_bill(self):
        self.post("1/connections/model", self.cloud)
        self.post("1/connections/marketplace", self.market)
        user = dict(name="reader", password=secrets.token_hex())
        self.post("users", dict(user, role="viewer", stores=[1]))
        self.post("login", user)
        status = self.status()[0]
        self.assertIsNone(status["model"])
        self.assertIsNone(status["marketplace"])
        for route, body in [
            ("model", self.cloud),
            ("marketplace", self.market),
            ("models", {}),
            ("download", dict(name=models.DOWNLOADS[0], confirm_download=True)),
        ]:
            self.post("1/connections/" + route, body, 403)
        self.post(
            "1/ask", dict(self.query, provider="openai", name="test-model", confirm_cloud=True), 403
        )
        self.assertEqual(len(self.seen), 2)

    def test_startup_override_and_cleanup(self):
        with patch.dict(
            os.environ, WM_1_CLIENT_ID=self.cid, WM_1_CLIENT_SECRET=self.key, HARBOR_MODEL="test:3b"
        ):
            self.assertTrue(self.status()[0]["marketplace"]["startup"])
            self.assertTrue(self.status()[1]["model"]["startup"])
            self.post("1/connections/marketplace", {"action": "disconnect"})
            self.post("1/connections/model", {"action": "disconnect"})
            self.assertFalse(self.status()[0]["ready"])
            self.assertIsNone(self.status()[0]["model"])
            self.assertIsNotNone(self.status()[1]["model"])
            connections.clear()
            self.assertTrue(self.status()[0]["ready"])
        self.assertFalse(self.status()[0]["ready"])

    def test_model_download_is_explicit_and_scoped(self):
        route = "1/connections/download"
        self.post(route, dict(name="evil", confirm_download=True), 400)
        self.post(route, dict(name="qwen2.5:3b", confirm_download=False), 400)
        with patch.object(httpx.AsyncHTTPTransport, "handle_async_request") as send:
            lines = [
                dict(status="pulling", done=4, completed=8, total=10, secret=self.key),
                dict(status="success"),
            ]
            send.return_value = httpx.Response(
                200, content="\n".join(map(json.dumps, lines)).encode()
            )
            raw = self.client.post(
                "/api/" + route, json=dict(name="qwen2.5:3b", confirm_download=True)
            )
            self.safe(raw.text)
            self.assertEqual(
                [json.loads(x)["status"] for x in raw.text.splitlines()], ["progress", "success"]
            )
            req = send.call_args.args[0]
            self.assertEqual(str(req.url), "http://127.0.0.1:11434/api/pull")
            self.assertEqual(json.loads(req.content), dict(model="qwen2.5:3b", stream=True))
            self.assertIsNone(self.status()[0]["model"])
