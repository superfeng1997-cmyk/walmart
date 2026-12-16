"""Destructive UI flows run ONLY in a temporary local database. No upstream calls."""

import argparse
import csv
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


def screen(page, url, offline=False, shots=None):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(10000)
    if offline:
        page.set_content(Path(url).read_text(encoding="utf8"))
    else:
        page.goto(url)

    def click(k):
        return page.locator(f'button[data-action="{k}"]').first.click()

    def nav(k):
        return page.locator(f'aside [data-v="{k}"]').click()

    def enter(k, v):
        return page.locator(f'[name="{k}"]').fill(v)

    def submit():
        return page.locator('dialog[open] button[type="submit"]').click()

    if not offline:
        enter("name", "店长")
        enter("password", secrets.token_urlsafe(24))
        page.locator("#setup button").click()
    expect(page.locator(".kpi")).to_have_count(4)
    for width in (390, 1440):
        page.set_viewport_size(dict(width=width, height=1000))
        if shots:
            page.screenshot(path=str(Path(shots) / f"overview-{width}.png"))
        for k in [
            "daily",
            "cube",
            "stock",
            "orders",
            "target",
            "ads",
            "task",
            "ai",
            "users",
            "data",
            "home",
        ]:
            if width < 1000:
                click("menu")
            nav(k)
            if k == "users":
                page.wait_for_selector("#accounts table")
            assert page.evaluate("document.documentElement.scrollWidth") <= width, (width, k)
    print("Desktop and mobile navigation passed", flush=True)
    nav("daily")
    expect(page.locator("tr.parent-row")).to_have_count(8)
    expect(page.locator("tr.sub-row")).to_have_count(0)
    expect(page.locator(".unit-matrix th")).to_have_count(20)
    first = page.locator("tr.parent-row").first
    first.locator("button").click()
    expect(page.locator("tr.sub-row")).to_have_count(8)
    assert (
        page.locator(".sum-row td.now-col").text_content().strip()
        == page.locator(".main-card b").inner_text().split("件")[0].strip()
    )
    assert page.evaluate("""()=>{
        const numbers=tr=>[...tr.cells].slice(1).map(td=>Number(td.textContent.replaceAll(',','')));
        const p=numbers(document.querySelector('tr.parent-row'));
        const children=[...document.querySelectorAll('tr.sub-row')].map(numbers);
        return p.every((v,i)=>i===4||children.reduce((a,c)=>a+c[i],0)===v)
        && p[3]===p[1]+p.slice(5).reduce((a,x)=>a+x,0)
        && p[2]===p[1]+p.slice(5,11).reduce((a,x)=>a+x,0)
        }""")
    if shots:
        page.screenshot(path=str(Path(shots) / "daily-expanded.png"))
    click("daily-all")
    expect(page.locator("tr.sub-row")).to_have_count(64)
    click("daily-all")
    expect(page.locator("tr.sub-row")).to_have_count(0)
    page.locator("#daily-include").check()
    expect(page.locator(".unit-matrix th")).to_have_count(19)
    page.locator("#daily-include").uncheck()
    page.locator("#daily-search").fill("HB-LA-1001")
    expect(page.locator("tr.parent-row")).to_have_count(1)
    expect(page.locator("tr.sub-row")).to_have_count(8)
    with page.expect_download() as daily_file:
        click("daily-export")
    with daily_file.value.path().open(encoding="utf-8-sig") as f:
        data = list(csv.reader(f))
    assert len(data) == 10 and len(data[0]) == 23 and data[1][0] == "父体"
    assert int(data[1][4]) == sum(int(r[4]) for r in data[2:])
    page.locator("#daily-search").fill("")
    nav("home")
    print("Daily sales, folding, aggregation, date ranges and export passed", flush=True)
    click("calendar")
    page.locator('[data-action=period][data-v="30"]').click()
    expect(page.locator("[data-action=calendar]")).to_contain_text("30 天")
    click("search")
    page.locator("#lookup").fill("HB-LA-1001")
    page.locator("#results button").first.click()
    expect(page.locator("dialog")).to_contain_text("HB-LA-1001")
    if not offline:
        page.wait_for_selector("#history table")
    page.keyboard.press("Escape")
    click("alert")
    expect(page.locator("#filter")).to_have_value("urgent")
    with page.expect_download() as file:
        click("export")
    assert "建议补货" in file.value.path().read_text(encoding="utf8")
    if offline:
        assert not errors, errors
        print("Offline demo passed")
        return

    nav("data")
    click("newstore")
    page.locator("dialog [name=name]").fill("待验证店铺")
    submit()
    expect(page.locator(".switch strong")).to_have_text("待验证店铺")
    expect(page.locator(".top .pill")).to_have_text("美国站")
    tests = [
        ("products", "sku,title,price,listing", "A,Metal chair,40,PUBLISHED"),
        ("variants", "sku,parent,parent_title", "A,CHAIRS,Chairs"),
        ("orders", "po,line,sku,day,units,sales,status", "PO1,1,A,DAY,3,120,Delivered"),
        ("stock", "sku,stock,inbound,eta,asof", "A,12,0,,DAY"),
        ("costs", "sku,effective,purchase,freight,duty,wfs,storage,fee", "A,DAY,10,3,2,6,1,15"),
        ("ads", "day,sku,campaign,term,clicks,spend,attributed", "DAY,A,Campaign,keyword,4,6,120"),
        ("refunds", "event,day,sku,amount,reason", "R,DAY,A,5,damaged"),
        ("rivals", "day,sku,rival,price", 'DAY,A,"A,Inc.",36'),
        ("payouts", "day,sku,net", "DAY,A,74"),
    ]
    day = page.evaluate("R.end")
    for k, h, line in tests:
        page.locator("#kind").select_option(k)
        page.locator("input[type=file]").set_input_files(
            dict(
                name=k + ".csv",
                mimeType="text/csv",
                buffer=(h + "\n" + line.replace("DAY", day)).encode(),
            )
        )
        page.locator("#import button").click()
        expect(page.locator("dialog")).to_contain_text("1 行")
        submit()
        expect(page.locator("#view")).to_contain_text(
            "CSV · " + page.evaluate("k=>session.specs[k].label", k)
        )
    click("coverage")
    page.locator("#coverage [type=checkbox]").check()
    submit()
    expect(page.locator("#view")).to_contain_text("广告覆盖")
    nav("daily")
    expect(page.locator(".sum-row .now-col")).to_have_text("—")
    expect(page.locator(".sum-row td").nth(2)).to_have_text("3")
    click("daily-toggle")
    page.locator("tr.sub-row button").first.click()
    click("family")
    enter("parent", "SEAT")
    enter("parent_title", "Seating")
    submit()
    expect(page.locator("dialog")).to_contain_text("SEAT")
    submit()
    expect(page.locator("tr.parent-row")).to_contain_text("Seating")
    nav("cube")
    for title, amount in [
        ("销售额", "$120.00"),
        ("广告前利润", "$31.00"),
        ("预估利润", "$25.00"),
        ("结算口径利润", "$23.00"),
    ]:
        block = page.locator(".stats > div").filter(has=page.get_by_text(title, exact=True))
        expect(block.locator("b")).to_have_text(amount)
    click("detail")
    click("calculator")
    expect(page.locator("#math")).to_contain_text("$0.60")
    enter("selling", "20")
    expect(page.locator("#math")).to_contain_text("即使不投广告")
    page.locator("dialog [data-action=detail]").click()
    click("follow")
    enter("subject", "联系供应商")
    submit()
    expect(page.locator("dialog")).not_to_be_visible()
    page.wait_for_selector("#app:not(.loading)")
    nav("task")
    expect(page.locator("#grid")).to_contain_text("联系供应商")
    click("task")
    page.locator("[name=state]").select_option("done")
    submit()
    expect(page.locator("#grid")).to_contain_text("已完成")
    nav("users")
    click("newuser")
    enter("name", "只读测试")
    pwd = secrets.token_urlsafe(16)
    enter("password", pwd)
    page.locator("[name=role]").select_option("viewer")
    submit()
    expect(page.locator("#accounts")).to_contain_text("只读测试")
    click("profile")
    click("logout")
    enter("name", "只读测试")
    enter("password", pwd)
    page.locator("#login button").click()
    expect(page.locator(".kpi")).to_have_count(4)
    expect(page.locator("#stores option")).to_have_count(1)
    expect(page.locator(".switch strong")).to_have_text("待验证店铺")
    nav("data")
    expect(page.locator("#import")).to_have_count(0)
    assert not errors, errors
    print("9 CSV datasets, profit and settlement, tasks and restricted sign-in passed")


def main(args):
    with sync_playwright() as p, tempfile.TemporaryDirectory() as folder:
        browser = p.chromium.launch(executable_path=args.chromium)
        if args.demo:
            screen(browser.new_page(), args.demo, True, args.shots)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WM_", "HARBOR_"))}
        proc = subprocess.Popen(
            [args.python, "start.py", "--no-browser", "--port", str(port)],
            env=dict(env, HARBOR_DATA=folder),
            cwd=ROOT,
        )
        try:
            url = f"http://127.0.0.1:{port}/"
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError("startup failed")
                try:
                    with urllib.request.urlopen(url + "api/session", timeout=1) as response:
                        assert b'"setup":true' in response.read()
                        break
                except OSError:
                    time.sleep(0.1)
            screen(browser.new_page(), url)
        finally:
            proc.terminate()
            proc.wait(timeout=10)
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo")
    parser.add_argument("--shots")
    parser.add_argument("--chromium")
    parser.add_argument("--python", default=".venv/bin/python")
    main(parser.parse_args())
