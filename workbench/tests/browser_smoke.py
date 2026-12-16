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
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def check_period(page, shots):
    """Test both the standalone reader and the HTTP implementation via their shared UI."""
    today = date.fromisoformat(page.evaluate("session.today"))
    previous = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
    first, last = previous - timedelta(days=3), previous + timedelta(days=4)
    original_daily = page.evaluate("R.matrix.units")
    calendar = page.locator('[data-action="calendar"]')
    form = page.locator("#period")
    start = form.locator("[name=start]")
    end = form.locator("[name=end]")
    apply = form.locator("[type=submit]")
    info = form.locator("#period-info")

    def select(key):
        form.locator(f'[data-action="period"][data-v="{key}"]').click()
        expect(form).not_to_be_visible()

    calendar.click()
    page.set_viewport_size({"width": 390, "height": 800})
    expect(form.locator(".month-grid:visible")).to_have_count(1)
    assert form.evaluate("(f) => f.scrollWidth <= f.clientWidth")
    form.locator('[data-shift="-1"]').click()
    form.locator('[data-shift="1"]').click()
    # From the first of a month, cross back a day without a pointer.
    month_start = (today - timedelta(days=1)).replace(day=1)
    form.locator(f'[data-day="{month_start}"]').focus()
    page.keyboard.press("ArrowLeft")
    expect(form.locator(f'[data-day="{month_start - timedelta(days=1)}"]')).to_be_focused()
    page.keyboard.press("Enter")
    expect(info).to_contain_text("共 1 天")
    end.fill(today.isoformat())
    start.fill((today - timedelta(days=90)).isoformat())
    expect(info).to_contain_text("90 天")
    expect(apply).to_be_disabled()
    end.fill((today + timedelta(days=1)).isoformat())
    expect(info).to_contain_text("结束日期不能晚于")
    end.fill((today - timedelta(days=1)).isoformat())
    start.fill(today.isoformat())
    expect(info).to_contain_text("开始日期不能晚于")
    start.fill("")
    expect(apply).to_be_disabled()
    form.locator('[data-action="close"]').click()
    expect(calendar).to_contain_text("14 天")

    page.set_viewport_size({"width": 1440, "height": 1000})
    calendar.click()
    start.fill(first.isoformat())
    end.fill(last.isoformat())
    expect(info).to_contain_text("共 8 天")
    expect(info).to_contain_text(str(first - timedelta(days=8)))
    expect(form.locator(".month-grid:visible")).to_have_count(2)
    if shots:
        page.mouse.move(1, 1)
        page.evaluate("Promise.all(document.getAnimations().map(a => a.finished))")
        page.screenshot(path=str(Path(shots) / "custom-dates.png"))
    apply.click()
    expect(calendar).to_contain_text("8 天")
    assert page.evaluate("[R.start, R.end, R.days]") == [str(first), str(last), 8]
    assert page.evaluate("R.matrix.units") == original_daily
    assert page.evaluate("""() => R.daily.length===8 &&
        R.daily.reduce((n,d)=>n+d.sales, 0)===R.total.sales &&
        R.products.reduce((n,p)=>n+p.stats.units, 0)===R.total.units &&
        R.terms.reduce((n,t)=>n+t.spend, 0)===R.total.spend &&
        [...R.orders, ...R.refunds].every(r=>r.day>=R.start && r.day<=R.end)""")
    daily = page.evaluate("R.daily")
    with page.expect_download() as download:
        page.locator('[data-action="export"]').click()
    assert f"{first}-{last}" in download.value.suggested_filename
    with download.value.path().open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert sum(int(r["销量"].replace(",", "")) for r in rows) == sum(d["units"] for d in daily)

    page.locator("aside [data-v=orders]").click()
    expect(calendar).to_contain_text("8 天")
    calendar.click()
    # Choose the endpoints in reverse order and restrict a previous report by a day.
    form.locator(f'[data-day="{last}"]').click()
    form.locator(f'[data-day="{first + timedelta(days=1)}"]').click()
    expect(info).to_contain_text("共 7 天")
    expect(form.locator('[data-v="7"]')).to_have_attribute("aria-pressed", "false")
    apply.click()
    expect(calendar).to_contain_text("7 天")
    assert page.evaluate("R.daily") == daily[1:]
    calendar.click()
    form.locator(f'[data-day="{last}"]').click()
    expect(info).to_contain_text("共 1 天")
    apply.click()
    expect(calendar).to_contain_text("1 天")
    assert page.evaluate("R.daily") == daily[-1:]
    with page.expect_download() as orders:
        page.locator('[data-action="export"]').click()
    with orders.value.path().open(encoding="utf-8-sig") as f:
        assert {r["下单日"] for r in csv.DictReader(f)} == {str(last)}
    for key, a, b in [
        ("today", today, today),
        ("yesterday", today - timedelta(days=1), today - timedelta(days=1)),
        ("month", today.replace(day=1), today),
        ("last-month", previous, today.replace(day=1) - timedelta(days=1)),
        ("90", today - timedelta(days=90), today - timedelta(days=1)),
        ("7", today - timedelta(days=7), today - timedelta(days=1)),
    ]:
        calendar.click()
        select(key)
        assert page.evaluate("[R.start, R.end]") == [str(a), str(b)]
        if key == "today":
            assert page.evaluate("R.total.units") == original_daily[0]
        if key == "90":
            assert page.evaluate("!hasComparison()")
    page.locator("aside [data-v=home]").click()
    print("Custom dates, shortcuts, daily independence and CSV date checks passed", flush=True)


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
        owner_password = secrets.token_urlsafe(24)
        enter("password", owner_password)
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
            "adAnalysis",
            "ads",
            "ai",
            "connections",
            "data",
            "phone",
            "home",
        ]:
            if width < 1000:
                click("menu")
            nav(k)
            expect(page.locator("aside .nav")).to_have_count(11)
            if k == "phone":
                expect(page.locator("#phone-setup")).to_contain_text("首次连接")
                expect(page.locator('[data-action="phone-enable"]')).to_have_count(
                    0 if offline else 1
                )
            expect(
                page.locator(
                    "aside [data-v=users],aside [data-v=task],.notify,"
                    "[data-action=follow],[data-action=newtask],[data-action=newuser]"
                )
            ).to_have_count(0)
            assert page.evaluate('!("tasks" in R) && !("members" in R)')
            if k == "connections":
                expect(page.locator("#connect-marketplace input").first).to_be_disabled()
                if offline:
                    page.locator('input[value="deepseek"]').check()
                    expect(page.locator("input[name=api_key]")).to_be_disabled()
                    page.locator("#ai-connection [data-action=connect-guide]").click()
                    expect(page.locator("dialog")).to_contain_text("启动本地版")
                    page.keyboard.press("Escape")
                    expect(page.locator(".integration-page button[type=submit]")).to_have_count(0)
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
    check_period(page, shots)
    click("calendar")
    page.locator('[data-action=period][data-v="30"]').click()
    expect(page.locator("[data-action=calendar]")).to_contain_text("30 天")
    click("search")
    page.locator("#lookup").fill("HB-LA-1001")
    page.locator("#results button").first.click()
    expect(page.locator("dialog")).to_contain_text("HB-LA-1001")
    expect(page.locator("[data-action=follow]")).to_have_count(0)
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
    expect(page.locator("dialog")).to_contain_text("Metal chair")
    expect(page.locator("[data-action=follow]")).to_have_count(0)
    page.keyboard.press("Escape")
    click("profile")
    expect(page.locator("dialog")).to_contain_text("本机账号")
    expect(page.locator("[data-action=password]")).to_be_visible()
    click("logout")
    enter("name", "店长")
    enter("password", owner_password)
    page.locator("#login button").click()
    expect(page.locator(".kpi")).to_have_count(4)
    expect(page.locator("#stores option:not([value=new])")).to_have_count(2)
    page.locator("#stores").select_option("2")
    expect(page.locator(".switch strong")).to_have_text("待验证店铺")
    nav("data")
    expect(page.locator("#import")).to_be_visible()
    expect(page.locator("aside [data-v=connections]")).to_be_visible()
    assert not errors, errors
    print("9 CSV datasets, profit and settlement, owner sign-in and store switching passed")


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
