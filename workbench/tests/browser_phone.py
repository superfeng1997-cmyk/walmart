"""Run a desktop and mobile Chromium flow through a loopback HTTPS proxy on Linux.

The test uses Playwright, OpenSSL, Pillow and zxing-cpp. No real accounts or network services.
"""

import argparse
import io
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import date, timedelta
from pathlib import Path

import zxingcpp
from phone_fixture import HOST
from PIL import Image
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = r"""
import os,secrets,sys,uvicorn
from unittest.mock import patch
from harbor.app import app
from harbor import phone_network,connections,models,db,daily

phone_network.PORT=int(os.environ["PHONE_TEST_PORT"])
phone_network.executable=lambda:sys.argv[2]
connections.set_model(1,connections.Model("openai","example-mini",secrets.token_hex(20)))
connections.set_seller(2,connections.Seller("test-client","test-secret"))
def quantities(kind,days,*,through=None,quantities_only=False):
    assert kind=="orders" and quantities_only
    return [dict(sku="LIVE-01",day=(through or db.today()).isoformat(),units=days+5)]

def answer(model,prompt):
    assert model.name=="example-mini" and model.key not in prompt
    assert "仅本地" not in prompt
    if "模拟回答" in prompt:
        return "模拟追问成功。"
    if "广告数据" in prompt:
        assert "优先复核毛利" in prompt
        return "模拟回答 [A01] 请先复核毛利。"
    return "模拟回答。<b>不是 HTML</b>"

with patch.object(daily.Marketplace,"fetch",side_effect=quantities),patch.object(models,"generate",side_effect=answer):
    uvicorn.run(app,port=int(sys.argv[1]),access_log=False)
"""


def exercise(browser, url, phone_url, shots):
    desktop = browser.new_page(locale="zh-CN", viewport={"width": 1440, "height": 990})
    errors = []
    external = []

    def watch(page):
        page.set_default_timeout(8500)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.on(
            "request",
            lambda r: (
                external.append(r.url.split("/")[2])
                if not r.url.startswith((url, phone_url, "data:"))
                else None
            ),
        )

    watch(desktop)

    def post(path, body):
        resp = desktop.request.post(url + "api/" + path, headers={"X-Harbor": "1"}, data=body)
        assert resp.ok, (path, resp.status)
        return resp.json()

    def desktop_click(k):
        desktop.locator(f'[data-action="phone-{k}"]:visible').first.click()

    def submit(k):
        desktop.locator(f"form#phone-{k} [type=submit]").click()

    def shot(page, name):
        if shots:
            Path(shots).mkdir(exist_ok=True, parents=True)
            page.mouse.move(0, 0)
            page.evaluate("scrollTo(0,0)")
            assert not page.locator(".phone-qr").count()
            page.screenshot(
                path=str(Path(shots) / (name + ".png")),
                animations="disabled",
                style="#toast,#notice{visibility:hidden}",
            )

    def mobile():
        ctx = browser.new_context(
            locale="zh-CN",
            viewport={"width": 390, "height": 844},
            is_mobile=True,
            has_touch=True,
            ignore_https_errors=True,
            device_scale_factor=2,
        )
        page = ctx.new_page()
        watch(page)
        return page

    def device(page, k, v=None):
        suffix = f'[data-v="{v}"]' if v is not None else ""
        page.locator(f'button[data-do="{k}"]{suffix}:visible').first.click()

    def sweep(page):
        for width in (320, 360, 390, 430, 768, 1440):
            page.set_viewport_size(dict(width=width, height=844))
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), (
                width,
                page.title(),
            )
            overflow = page.evaluate("""Array.from(document.querySelectorAll(
             'dialog[open],.hero>.row,.metrics,nav,header,.grid,.ad-row,.pair,.compose'
            )).filter(el=>el.scrollWidth>el.clientWidth+1)
               .map(el=>[el.className,el.clientWidth,el.scrollWidth])""")
            assert not overflow, (width, overflow)
        page.set_viewport_size(
            dict(width=390 if page != desktop else 1440, height=844 if page != desktop else 990)
        )

    desktop.goto(url)
    post("setup", dict(name="店铺管理员", password=secrets.token_hex(18), demo=True))
    post("stores", dict(name="美国站 · 第二店铺"))
    post("1/ad-memory", dict(version=0, action="add", rule=dict(text="优先复核毛利")))
    post("1/ad-memory", dict(version=1, action="add", rule=dict(text="仅本地", local_only=True)))
    desktop.reload()
    desktop.locator('aside [data-v="phone"]').click()
    expect(desktop.locator("#phone-setup")).to_contain_text("未开启")
    expect(desktop.locator("#phone-remember")).not_to_be_checked()
    sweep(desktop)
    shot(desktop, "phone-setup")
    desktop_click("check")
    expect(desktop.locator("#phone-setup")).to_contain_text("已连接")
    desktop.locator("#phone-remember").check()
    desktop_click("enable")
    expect(desktop.locator(".phone-link span")).to_have_text(phone_url.rstrip("/"), timeout=18000)
    assert desktop.request.get(url + "api/phone/status").json()["remember"]
    desktop_click("issue")
    checks = desktop.locator("#phone-issue [name=shop]")
    expect(checks.nth(0)).to_be_checked()
    expect(checks.nth(1)).not_to_be_checked()
    checks.nth(1).check()
    desktop.locator("#phone-issue [name=label]").fill("随身手机")
    submit("issue")
    qr = desktop.locator(".phone-qr")
    expect(qr).to_be_visible()
    decoded = zxingcpp.read_barcode(Image.open(io.BytesIO(qr.screenshot(animations="disabled"))))
    assert decoded and decoded.text.startswith(phone_url + "#pair=")
    page = mobile()
    loc = page.locator
    page.goto(decoded.text)
    expect(loc("#pair")).to_contain_text("确认绑定")
    assert page.url == phone_url
    assert not page.evaluate("localStorage.length+sessionStorage.length")
    sweep(page)
    loc("#pair button").click()
    expect(loc(".hero")).to_contain_text("今日销量")
    expect(qr).to_have_count(0)
    expect(desktop.locator(".phone-device")).to_contain_text("随身手机")
    sweep(desktop)
    sweep(page)
    shot(page, "phone-overview")
    assert page.evaluate("document.cookie") == "" and not errors, errors
    assert page.evaluate("fetch('/api/session').then(r=>r.status)") == 404
    assert (
        page.evaluate("fetch('/manifest.webmanifest').then(r=>r.json()).then(v=>v.start_url)")
        == "/"
    )
    for asset in ("icon-192.png", "icon-512.png", "apple-touch-icon.png"):
        assert page.evaluate("p=>fetch(p).then(r=>r.ok)", "/" + asset)
    first = loc(".today b").inner_text()
    report = desktop.request.get(url + "api/1/report?days=14").json()
    assert int(first.replace(",", "")) == report["matrix"]["units"][0]
    assert loc(".metrics strong").first.inner_text() == "${:,.2f}".format(
        report["total"]["sales"] / 100
    )
    device(page, "range")
    today = date.fromisoformat(report["matrix"]["dates"][0])
    loc("#dates [name=start]").fill(str(today - timedelta(days=93)))
    loc("#dates button.primary").click()
    expect(loc("#date-error")).to_contain_text("90 天")
    loc("#dates [name=start]").fill(str(today - timedelta(days=8)))
    loc("#dates button.primary").click()
    expect(loc(".footline")).to_contain_text("8 天")
    expect(loc(".today b")).to_have_text(first)
    device(page, "range")
    device(page, "preset", "14")
    expect(loc(".footline")).to_contain_text("14 天")
    device(page, "tab", "daily")
    expect(loc("thead th")).to_have_count(17)
    expect(loc("tr.child")).to_have_count(0)
    loc(".parent button").first.click()
    expect(loc("tr.child").first).to_be_visible()
    children = loc("tr.child td:nth-child(2)").all_text_contents()
    assert sum(int(n) for n in children) == int(loc(".parent td:nth-child(2)").first.inner_text())
    sweep(page)
    shot(page, "phone-daily")
    loc(".table").evaluate("el=>el.scrollLeft=el.scrollWidth")
    assert loc(".table").evaluate("el=>el.scrollLeft>0")
    loc(".parent button").first.click()
    expect(loc("tr.child")).to_have_count(0)
    loc("#search").fill(report["matrix"]["groups"][0]["children"][0]["sku"])
    expect(loc(".parent")).to_have_count(1)
    expect(loc(".child").first).to_be_visible()
    loc(".parent button").first.click()
    expect(loc(".child")).to_have_count(0)
    loc(".parent button").first.click()
    loc(".child button").first.click()
    expect(loc("#sheet")).to_contain_text("前 15 天")
    expect(loc(".sku-dates .row")).to_have_count(16)
    sweep(page)
    device(page, "close")
    device(page, "tab", "stock")
    loc("#stock-filter").select_option("attention")
    loc("details.inventory").first.locator("summary").click()
    expect(loc("details[open]")).to_contain_text("预计售罄")
    sweep(page)
    shot(page, "phone-stock")
    device(page, "tab", "ads")
    loc("#dimension").select_option("campaign")
    expect(loc(".ad-row").first).to_be_visible()
    sweep(page)
    shot(page, "phone-ads")

    device(page, "ad-chat")
    expect(loc("#content")).to_contain_text("本店暂未授权 AI")
    desktop_click("ai")
    submit("ai")
    expect(desktop.locator(".phone-device")).to_contain_text("本店 AI 已授权")
    device(page, "refresh")
    expect(loc(".context")).to_contain_text("example-mini")
    expect(loc(".context")).to_contain_text("广告活动")
    expect(loc(".context")).not_to_contain_text("仅本地")
    loc("details.guide summary").last.click()
    memory = loc("[name=memory]")
    expect(memory).not_to_be_checked()
    memory.check()
    device(page, "hint", "0")
    loc("#ask button").click()
    expect(loc("#sheet")).to_contain_text("1 条勾选的记忆")
    device(page, "close")
    expect(loc(".answer")).to_have_count(0)
    loc("#ask button").click()
    device(page, "send")
    expect(loc(".answer")).to_contain_text("[A01]")
    loc("#question").fill("继续分析。")
    loc("#ask button").click()
    device(page, "send")
    expect(loc(".answer").last).to_contain_text("模拟追问成功")
    sweep(page)
    shot(page, "phone-ai")
    device(page, "mode", "ops")
    expect(loc(".answer")).to_have_count(0)
    device(page, "hint", "0")
    loc("#ask button").click()
    device(page, "send")
    expect(loc(".answer")).to_contain_text("<b>")
    expect(loc(".answer b")).to_have_count(0)
    device(page, "tab", "daily")
    loc("#shops").select_option("2")
    expect(loc(".today b")).to_have_text("6")
    expect(loc("tr.sum td").nth(1)).to_have_text("20")
    expect(loc(".source")).to_contain_text("Marketplace")
    device(page, "history")
    expect(loc("tr.sum td").nth(1)).to_have_text("20")
    expect(loc(".source")).to_contain_text("Marketplace")
    device(page, "source")
    expect(loc(".today b")).to_have_text("—")
    device(page, "source")
    expect(loc(".today b")).to_have_text("6")
    device(page, "tab", "ai")
    expect(loc("#content")).to_contain_text("本店暂未授权 AI")
    expect(loc(".answer")).to_have_count(0)
    desktop_click("revoke")
    submit("revoke")
    expect(desktop.locator(".phone-device")).to_have_count(0)
    device(page, "refresh")
    expect(loc("#pair")).to_be_visible()
    expect(loc("#content")).to_have_count(0)
    page.context.close()
    second = mobile()
    second.goto(phone_url)
    expect(second.locator("#pin")).to_be_visible()
    shot(second, "phone-pin")
    desktop_click("issue")
    submit("issue")
    pin = desktop.locator(".phone-code b").inner_text().replace(" ", "")
    second.locator("#pin").fill(pin)
    second.locator("#pair button").click()
    expect(second.locator(".hero")).to_be_visible()
    expect(second.locator("#shops")).to_have_count(0)
    expect(qr).to_have_count(0)
    assert second.evaluate("fetch('/m/2/overview').then(r=>r.status)") == 403
    device(second, "settings")
    sweep(second)
    device(second, "unbind")
    device(second, "confirm-unbind")
    expect(second.locator("#pin")).to_be_visible()
    assert not desktop.request.get(url + "api/phone/status").json()["devices"]
    second.context.close()
    desktop_click("stop")
    submit("stop")
    expect(desktop.locator("#phone-remember")).not_to_be_checked()
    with socket.socket() as sock:
        sock.settimeout(2)
        assert sock.connect_ex(("127.0.0.1", int(phone_url.rsplit(":", 1)[1].strip("/")))) != 0
    assert not external, external
    assert not errors, errors
    print(
        "OK desktop, private HTTPS, scanned QR, PIN, scoped sales/ads/stock/AI, revoke, unbind and shutdown"
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--chromium")
    parser.add_argument("--python", default=".venv/bin/python")
    parser.add_argument("--shots")
    args = parser.parse_args()
    with socket.socket() as local, socket.socket() as proxy:
        local.bind(("127.0.0.1", 0))
        proxy.bind(("127.0.0.1", 0))
        port = local.getsockname()[1]
        pport = proxy.getsockname()[1]
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        folder = Path(tmp)
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-subj",
                f"/CN={HOST}",
                "-addext",
                f"subjectAltName=DNS:{HOST}",
                "-keyout",
                "loopback.key",
                "-out",
                "loopback.crt",
            ],
            cwd=tmp,
            check=True,
            capture_output=True,
        )
        cli = folder / "test-serve"
        cli.write_text("#!" + sys.executable + "\n" + (ROOT / "tests/phone_fixture.py").read_text())
        cli.chmod(0o700)
        browser = pw.chromium.launch(
            executable_path=args.chromium,
            args=[f"--host-resolver-rules=MAP {HOST} 127.0.0.1", "--no-proxy-server"],
        )
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("WM_", "HARBOR_", "PYTHONPATH", "TS_", "TAILSCALE_"))
        }
        env.update(HARBOR_DATA=tmp, PHONE_TEST_PORT=str(pport), PHONE_TEST_ROOT=tmp)
        proc = subprocess.Popen(
            [args.python, "-c", FIXTURE, str(port), str(cli)], cwd=ROOT, env=env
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
            exercise(browser, url, f"https://{HOST}:{pport}/", args.shots)
        finally:
            proc.terminate()
            proc.wait(timeout=15)
            browser.close()


if __name__ == "__main__":
    main()
