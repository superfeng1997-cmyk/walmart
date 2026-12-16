"""Verify the connection UI against a disposable local backend with no upstream traffic."""

import argparse
import os
import secrets
import socket
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = r"""
import httpx, json, sys, uvicorn
from unittest.mock import patch
from harbor.app import app
from harbor.models import PROBE

def reply(self, req):
    url=str(req.url)
    if url.startswith("https://developer.api.walmart.com/"):
        assert req.method == "GET" and req.headers.get("wm_sec.auth_signature")
        if url.endswith("/latestReportDate"):
            return httpx.Response(200,json={"latestReportDate":"2026-01-02"})
        if "/campaigns?" in url:
            return httpx.Response(200,json=[{"advertiserId":int(req.url.params["advertiserId"]),"campaignId":42}])
        raise AssertionError("Unexpected advertising request")
    if url.endswith("/v3/token"):
        return httpx.Response(200,json={"access_token":"fixture"})
    if url.startswith("https://marketplace.walmartapis.com/v3/items?"):
        return httpx.Response(200,json={"ItemResponse":[{
            "sku":"TABLE-3","productName":"Table","price":{"currency":"USD","amount":"10.00"}
        }]})
    if url.endswith("/api/tags"):
        return httpx.Response(200,json={"models":[{"name":"qwen2.5:3b"},{"name":"test:1b"}]})
    if url.endswith("/api/generate"):
        prompt=json.loads(req.content)["prompt"]
        if "\n本店记忆 " in prompt:
            context=json.loads(prompt.split("\n本店记忆 ")[1].split("\n")[0])
            return httpx.Response(200,json={"response":"本机示例收到 "+" ".join(context)})
        if "\n本轮追问 " in prompt:
            assert "Local answer" in prompt and "首次解读及近期问答" in prompt
            return httpx.Response(200,json={"response":"本机追问 [A01]"})
        return httpx.Response(200,json={"response":"Local answer"})
    if url.endswith("/models"):
        return httpx.Response(200,json={"data":[{"id":"example-mini"}]})
    if url.endswith("/responses"):
        body=json.loads(req.content)
        if body["model"]=="invalid":
            return httpx.Response(401,text=req.headers.get("Authorization"))
        assert body["input"]==PROBE or "TABLE-3" not in body["input"]
        text="OK" if body["input"]==PROBE else "Cloud answer [P01]"
        if "\n广告数据 " in body["input"]:
            assert "private-campaign" not in body["input"] and "PRIVATE-SKU" not in body["input"]
            text="[A01] 先核对归因窗口，确认库存后再复盘。<img onerror='alert(1)'>"
            if body["model"]=="memory-test":
                prompt=body["input"]
                assert "仅本机使用的偏好" not in prompt
                rules=json.loads(prompt.split("\n本店记忆 ")[1].split("\n")[0]) if "\n本店记忆 " in prompt else []
                text="模拟解读 [A01] 先核对归因窗口，再复核库存。"
                if rules:
                    text+="\n本轮收到的偏好有 "+" ".join(rules)
            elif "\n本轮追问 " in body["input"]:
                prompt=body["input"]
                current=json.loads(prompt.split("\n本轮追问 ")[1].split("\n广告数据 ")[0])
                history=json.loads(prompt.split("\n首次解读及近期问答 ")[1].split("\n本轮追问 ")[0])
                assert 1<=len(history)<=4 and history[0]["分析师"]==text
                assert "signature" not in prompt and "desk lamp" not in prompt
                if current=="测试失败":
                    return httpx.Response(429,json={})
                text="继续解释 [A01]，"+current
        return httpx.Response(200,json={"output":[{"type":"message","content":[
            {"type":"output_text","text":text}
        ]}]})
    raise AssertionError("unexpected request")

async def stream(self,req):
    assert str(req.url)=="http://127.0.0.1:11434/api/pull"
    return httpx.Response(200,content=b'{"status":"pulling","total":10,"completed":8}\n{"status":"success"}\n')

with patch.object(httpx.HTTPTransport,'handle_request',reply),patch.object(httpx.AsyncHTTPTransport,'handle_async_request',stream):
    uvicorn.run(app,port=int(sys.argv[1]),access_log=False)
"""


def exercise(page, url, shots):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(10000)
    page.goto(url)
    loc = page.locator
    key = secrets.token_hex(24)
    loc("#setup [name=name]").fill("测试管理员")
    loc("#setup [name=password]").fill(secrets.token_hex(24))
    loc("#setup button").click()
    loc(".top .settings-link").click()
    expect(loc("#connect-marketplace [name=client_secret]")).to_be_disabled()
    loc("#connect-marketplace [data-action=newstore]").click()
    loc("#newstore input").fill("美国站 · 体验店")
    loc("#newstore button").click()
    expect(loc("#connect-marketplace [name=client_secret]")).to_be_enabled()
    expect(loc(".switch strong")).to_have_text("美国站 · 体验店")
    if shots:
        page.mouse.move(0, 0)
        page.screenshot(path=str(Path(shots) / "settings.png"))
    for width in (320, 390, 768, 1200, 1440):
        page.set_viewport_size(dict(width=width, height=960))
        assert page.evaluate("document.documentElement.scrollWidth") <= width
    loc("aside [data-v=daily]").click()
    loc("#daily-source").select_option("api")
    loc("#sales-board [data-v=connections]").click()
    loc("#connect-marketplace [name=client_id]").fill(secrets.token_hex())
    loc("#connect-marketplace [name=client_secret]").fill(key)
    loc("#connect-marketplace button[type=submit]").click()
    status = loc("#seller-connection .active-connection")
    expect(status).to_be_visible()
    assert key not in page.content()
    status.locator("[data-action=connect-check]").click()
    loc("#connect-change button").click()
    expect(loc("dialog")).not_to_be_visible()
    status.locator("[data-action=nav]").click()
    loc("#sync button").click()
    expect(loc("dialog")).to_contain_text("TABLE-3")
    loc("#commit button").click()
    expect(loc("#view")).to_contain_text("API ·")
    loc("aside [data-v=connections]").click()
    loc("[data-action=connect-download]").click()
    loc("#connect-download input").check()
    loc("#connect-download button[type=submit]").click()
    expect(loc("#model-feedback")).to_contain_text("已下载")
    model_id = loc("#connect-model [name=name]")
    expect(model_id).to_have_value("qwen2.5:3b")
    loc("[data-action=connect-list]").click()
    loc("[name=discovered]").select_option("test:1b")
    expect(model_id).to_have_value("test:1b")
    loc("#connect-model button[type=submit]").click()
    ai = loc("#ai-connection .active-connection")
    expect(ai).to_contain_text("test:1b")
    expect(ai.locator("[data-v=adAnalysis]")).to_be_visible()
    ai.locator("[data-v=ai]").click()
    loc("#ask input[name=question]").fill("我的库存如何？")
    loc("#ask [type=submit]").click()
    expect(loc(".answer")).to_have_text("Local answer")
    loc("#ask [data-v=connections]").click()
    loc("#ai-connection summary").click()
    loc("input[value=openai]").check()
    api_key = loc("input[name=api_key]")
    api_key.fill(key)
    loc("input[value=deepseek]").check()
    expect(api_key).to_have_value("")
    loc("input[value=openai]").check()
    api_key.fill(key)
    model_id.fill("invalid")
    loc("input[name=confirm_cost]").check()
    loc("#connect-model [type=submit]").click()
    expect(loc("#model-feedback")).to_contain_text("HTTP 401")
    expect(api_key).to_have_value("")
    expect(ai).to_contain_text("test:1b")
    assert key not in page.content()
    api_key.fill(key)
    loc("[data-action=connect-list]").click()
    expect(model_id).to_have_value("example-mini")
    loc("input[name=confirm_cost]").check()
    loc("#connect-model [type=submit]").click()
    expect(ai).to_contain_text("example-mini")
    page.reload()
    expect(loc(".switch strong")).to_have_text("美国站 · 体验店")
    loc("aside [data-v=ai]").click()
    loc("#ask input[name=question]").fill("识别需要补货的商品")
    confirm = loc("#ask [name=confirm_cloud]")
    confirm.check()
    loc("#ask [name=details]").check()
    expect(confirm).not_to_be_checked()
    confirm.check()
    loc("#ask [type=submit]").click()
    expect(loc(".answer")).to_have_text("Cloud answer TABLE-3")
    expect(confirm).not_to_be_checked()
    loc(".top .settings-link").click()
    loc("#stores").select_option("1")
    expect(loc("#connect-marketplace [name=client_secret]")).to_be_disabled()
    expect(ai).to_have_count(0)
    loc("#stores").select_option("2")
    expect(ai).to_contain_text("example-mini")
    for active in (ai, status):
        active.locator("[data-action=connect-disconnect]").click()
        loc("#connect-change button").click()
        expect(active).to_have_count(0)
    assert key not in page.content()
    assert key not in page.evaluate("JSON.stringify([localStorage, sessionStorage, session])")
    assert not errors, errors
    print(
        "Marketplace, preview, Ollama download and Q&A, cloud opt-in, switching and disconnect OK"
    )


def main(run=exercise, fixture=FIXTURE):
    parser = argparse.ArgumentParser()
    parser.add_argument("--chromium")
    parser.add_argument("--python", default=".venv/bin/python")
    parser.add_argument("--shots")
    args = parser.parse_args()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.chromium)
        proc = subprocess.Popen(
            [args.python, "-c", fixture, str(port)],
            cwd=ROOT,
            env=dict(
                {k: v for k, v in os.environ.items() if not k.startswith(("WM_", "HARBOR_"))},
                HARBOR_DATA=tmp,
            ),
        )
        url = f"http://127.0.0.1:{port}/"
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError("Startup failed")
                try:
                    with urllib.request.urlopen(url + "api/session", timeout=1) as r:
                        assert b'"setup":true' in r.read()
                        break
                except OSError:
                    time.sleep(0.1)
            run(
                browser.new_page(locale="zh-CN", viewport={"width": 1440, "height": 900}),
                url,
                args.shots,
            )
        finally:
            proc.terminate()
            proc.wait(timeout=10)
            browser.close()


if __name__ == "__main__":
    main()
