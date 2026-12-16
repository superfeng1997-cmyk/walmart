"""A deterministic replacement for Codex stdio and the download. Never contacts a model."""

import json
import queue
import secrets
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from harbor import codex_client, codex_install, subscriptions
from harbor.models import PROBE

URL = (
    "https://auth.openai.com/oauth/authorize?state=only-a-test&code_challenge=fixture"
    "&redirect_uri=http%3A%2F%2F127.0.0.1%3A1455%2Fauth%2Fcallback"
)
MODEL = "example-chat"


class MockClient(codex_client.Client):
    """Use the real account checks, request construction and streamed response parser."""

    def __init__(self):
        self.login_id = self.url = self.plan = ""
        self.account = None
        self._identity = None
        self._events = queue.Queue()
        self._alive = True
        self.home = tempfile.TemporaryDirectory()
        self.cwd = Path(self.home.name)
        self.prompts = []
        self.threads = []
        self.item_kind = "agentMessage"
        self.error = None
        self.read_only = True
        self.api = "chatgpt"

    @property
    def alive(self):
        return self._alive

    def close(self):
        self._alive = False
        self.url = self.login_id = ""
        self.home.cleanup()

    def _check_callback_port(self):
        pass  # The simulated flow never binds or contacts the real CLI callback.

    def finish(self, *, success=True):
        self.account = dict(type=self.api, email="example@fixture.invalid", planType="plus")
        self._events.put(
            dict(
                method="account/login/completed",
                params=dict(success=success, loginId=self.login_id),
            )
        )

    def _rpc(self, method, params, *, timeout=25, notices=None):
        if method == "account/read":
            return {"account": self.account}
        if method == "account/login/start":
            assert params == {"type": "chatgpt"}
            return {"type": "chatgpt", "loginId": secrets.token_hex(8), "authUrl": URL}
        if method == "model/list":
            return {
                "data": [
                    {"id": "example-small"},
                    {"id": MODEL, "isDefault": True},
                    {"id": "example-hidden", "hidden": True},
                    {"id": "<invalid>"},
                ]
            }
        if method == "thread/start":
            assert (
                params["modelProvider"] == "openai"
                and params["allowProviderModelFallback"] is False
            )
            assert (
                params["ephemeral"] and params["environments"] == [] and not params["dynamicTools"]
            )
            assert params["sandbox"] == "read-only" and params["approvalPolicy"] == "never"
            tid = secrets.token_hex(12)
            self.threads.append(tid)
            return dict(
                thread=dict(id=tid, ephemeral=True),
                modelProvider=params["modelProvider"],
                approvalPolicy=params["approvalPolicy"],
                model=params["model"],
                sandbox=dict(type="readOnly", networkAccess=not self.read_only),
            )
        if method == "turn/start":
            assert params["environments"] == [] and len(params["input"]) == 1
            tid = params["threadId"]
            assert tid == self.threads[-1]
            turn = secrets.token_hex(8)
            prompt = params["input"][0]["text"]
            self.prompts.append(prompt)
            assert "example@fixture.invalid" not in prompt and "only-a-test" not in prompt
            if prompt == PROBE:
                text = "OK"
            elif "\n本轮追问 " in prompt:
                assert "首次解读及近期问答" in prompt
                text = "追问示例 [A01]，建议核对归因窗口和库存。"
            elif "\n广告数据 " in prompt:
                text = "解读示例 [A01]，先复核花费，再判断是否调整投放。"
                if "\n本店记忆 " in prompt:
                    text += "已应用本店规则。"
            else:
                text = "简报示例，先核实 [P01] 的可售库存。"

            def item(phase, value):
                return dict(
                    method="item/completed",
                    params=dict(
                        threadId=tid,
                        turnId=turn,
                        item=dict(type=self.item_kind, phase=phase, text=value),
                    ),
                )

            notices.append(item("commentary", "此内容不是最终回答"))
            self._events.put(item("final_answer", text))
            self._events.put(
                dict(
                    method="turn/completed",
                    params=dict(
                        threadId=tid,
                        turn=dict(
                            id=turn,
                            status="failed" if self.error else "completed",
                            error=self.error,
                        ),
                    ),
                )
            )
            return dict(turn=dict(id=turn))
        if method == "thread/unsubscribe":
            assert params["threadId"] == self.threads[-1]
            return {"status": "unsubscribed"}
        raise AssertionError(method)


@contextmanager
def simulated_codex(installed=True, *, auto=False):
    real_login_url = subscriptions.login_url
    package = dict(version="0.178.0", size=155586237, binary_size=314390496, installed=installed)

    def status():
        return dict(package)

    def install():
        for state in [
            dict(status="progress", total=20, done=10),
            dict(status="verifying"),
            dict(status="success"),
        ]:
            yield json.dumps(state) + "\n"
        package["installed"] = True

    def login_url(sid, owner, binding):
        url = real_login_url(sid, owner, binding)
        if auto:
            subscriptions.require(sid, owner, binding).client.finish()
        return url

    with (
        patch.object(subscriptions, "Client", MockClient),
        patch.object(codex_install, "status", status),
        patch.object(codex_install, "install", install),
        patch.object(subscriptions, "login_url", login_url),
    ):
        yield
