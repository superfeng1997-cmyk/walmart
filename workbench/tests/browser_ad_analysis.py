"""End-to-end checks for the ad analysis screen, backed by synthetic data and stubbed model transport."""

import base64
import csv
import secrets
from datetime import date, timedelta
from pathlib import Path

from browser_connections import ROOT, main
from playwright.sync_api import expect


def exercise(page, url, shots):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    loc = page.locator
    page.set_default_timeout(8000)

    def click(k, root=""):
        loc(f'{root} [data-action="{k}"]:visible').first.click()

    def nav(name):
        loc(f'aside [data-v="{name}"]').click()

    def escape():
        page.keyboard.press("Escape")
        expect(loc("dialog")).not_to_be_visible()

    def submit():
        loc("dialog [type=submit]").click()
        expect(loc("dialog")).not_to_be_visible()

    def shot(name):
        if shots:
            Path(shots).mkdir(parents=True, exist_ok=True)
            page.mouse.move(0, 0)
            page.evaluate("scrollTo(0,0)")
            page.screenshot(
                path=str(Path(shots) / (name + ".png")),
                animations="disabled",
                style="#toast{visibility:hidden}",
            )

    def sweep():
        for w in [320, 390, 730, 980, 1120, 1440]:
            page.set_viewport_size(dict(width=w, height=980))
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), w
            if loc("dialog[open]").count():
                assert loc("dialog").evaluate("d=>d.scrollWidth<=d.clientWidth"), w

    def post(path, data):
        response = page.request.post(url + "api/" + path, headers={"X-Harbor": "1"}, data=data)
        assert response.ok, (path, response.status, response.text()[:100])
        return response.json()

    def upload(kind, data, sid=1, **options):
        b = dict(kind=kind, content=data)
        if options:
            b.update(source="upload", content=base64.b64encode(data.encode()).decode())
            match = post(f"{sid}/preview", b)["match"]
            b.update(mapping=match["mapping"], **options)
        pack = post(f"{sid}/preview", b)
        return post(f"{sid}/commit", dict(token=pack["token"]))

    # Portable file has no HTTP server or live credentials.
    page.set_content((ROOT / "demo.html").read_text())
    nav("adAnalysis")
    expect(loc("aside")).not_to_contain_text("竞品与 Listing")
    expect(loc(".aa-review")).to_contain_text("本机筛查")
    expect(loc(".aa-review")).to_contain_text("优先复核")
    expect(loc("#analysis-source option")).to_have_count(3)
    sweep()
    shot("analysis")
    page.set_viewport_size(dict(width=390, height=980))
    shot("analysis-mobile")
    page.set_viewport_size(dict(width=1440, height=980))
    click("analysis-connect")
    expect(loc("dialog")).to_contain_text("启动本地版")
    escape()
    loc("#analysis-source").select_option(index=2)
    loc("#analysis-dimension").select_option("search")
    expect(loc(".heading [data-action=calendar]")).to_have_count(0)
    expect(loc(".aa-caption")).to_contain_text("全部时间")
    shot("analysis-keywords")
    loc(".aa-name").first.click()
    expect(loc("dialog")).to_contain_text("归因订单")
    sweep()
    escape()
    click("analysis-goals")
    loc("dialog [name=target]").fill("1")
    loc("dialog [name=clicks]").fill("999999")
    submit()
    expect(loc(".aa-list")).to_contain_text("样本不足")
    nav("home")
    loc('[data-action=alert][data-v="cube:unpub"]').click()
    expect(loc("#filter")).to_have_value("unpub")
    expect(loc("#grid")).to_contain_text("UNPUBLISHED")
    print(
        "Standalone analysis, responsive layout, no fake AI, goal effects and relocated listing filter OK",
        flush=True,
    )
    page.goto(url)
    post("setup", dict(name="测试账号", password=secrets.token_hex(), demo=False, store="Shop 1"))
    post("stores", dict(name="Shop 2"))
    post("stores", dict(name="Shop 3"))
    today = page.request.get(url + "api/session").json()["today"]
    day = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    upload(
        "products",
        "sku,title,price,listing\nPRIVATE-SKU,Desk Lamp,40,PUBLISHED\nPRIVATE-SKU2,Book,10,UNPUBLISHED",
    )
    upload(
        "ads",
        f"""day,sku,campaign,term,clicks,spend,attributed
{day},PRIVATE-SKU,private-campaign,=example,20,15,0
{day},PRIVATE-SKU,private-campaign,desk lamp,30,21,35
{day},PRIVATE-SKU2,Other,decor,7,9,0
{day},PRIVATE-SKU2,Other,book,30,30,100
{day},PRIVATE-SKU2,Other,office,0,0,0
{day},PRIVATE-SKU2,Other,bad,0,1,0""",
    )
    upload(
        "ads",
        f"Date,Campaign Name,Keyword,Clicks,Ad Spend,Total Attributed Sales (14 Days)\n{day},private-campaign,lamp word,23,22,60",
        analysis=True,
    )
    periods = """Campaign Name,Campaign Id,Ad Group Id,Item Id,Searched Keyword,Bidded Keyword,Match Type,Impressions,Clicks,Ad Spend,Orders,Total Attributed Sales,Units Sold
private-campaign,201,20,501,yellow lamp,lamp,broad,1000,40,12,2,40,3
private-campaign,201,20,501,green lamp,lamp,broad,400,20,14,0,0,0"""
    pid = upload("ads", periods, all_time=True, attribution_days="14")["report_id"]
    upload(
        "ads",
        periods,
        sid=2,
        period_start="2026-01-01",
        period_end="2026-02-15",
        attribution_days="14",
    )
    post(
        "1/connections/model",
        dict(
            action="enable",
            provider="openai",
            api_key=secrets.token_hex(),
            name="example-mini",
            confirm_cost=True,
        ),
    )
    post("2/connections/model", dict(action="enable", provider="ollama", name="test:1b"))
    page.reload()
    nav("adAnalysis")
    expect(loc(".aa-totals")).to_contain_text("$76.00")
    expect(loc(".aa-totals")).to_contain_text("$36.00")
    expect(loc(".aa-totals")).to_contain_text("56.3%")
    expect(loc(".aa-caption")).to_contain_text("广告覆盖已核对 0/14 天")
    expect(loc("#grid tbody tr")).to_have_count(6)
    assert all(
        loc("#filter [value=" + k + "]").inner_text().endswith("1")
        for k in ["zero", "high", "good", "low", "idle", "check"]
    )
    click("analysis-filter")
    expect(loc("#grid tbody tr")).to_have_count(2)
    with page.expect_download() as result:
        click("analysis-export")
    with result.value.path().open(encoding="utf-8-sig") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 2 and rows[0]["投放词或分组"] == "'=example"
    assert rows[1]["参考平均 CPC USD"] == "0.35" and rows[1]["建议"]
    loc("#filter").select_option("high")
    loc(".aa-name").first.click()
    expect(loc("dialog")).to_contain_text("$10.50")
    expect(loc("dialog")).to_contain_text("$0.35")
    click("analysis-ask", "dialog")
    expect(loc("[name=focus]")).to_have_value("cost")
    expect(loc("dialog [name=confirm_cloud]")).not_to_be_checked()
    expect(loc("dialog [name=share_terms]")).to_have_count(0)
    assert not loc("#analysis-ask").evaluate("el=>el.checkValidity()")
    loc("dialog [name=question]").fill("这组先查什么？")
    sweep()
    loc("dialog [name=confirm_cloud]").check()
    submit()
    expect(loc(".aa-answer")).to_contain_text("先核对归因")
    expect(loc(".aa-answer img")).to_have_count(0)
    expect(loc(".aa-answer button")).to_contain_text("desk lamp")
    loc(".aa-answer button").click()
    expect(loc("dialog")).to_contain_text("desk lamp")
    escape()
    with page.expect_download() as text:
        click("analysis-text")
    explanation = text.value.path().read_text(encoding="utf-8-sig")
    assert "这组先查什么" in explanation and "[A01] desk lamp" in explanation
    click("analysis-ask")
    expect(loc("dialog [name=confirm_cloud]")).not_to_be_checked()
    escape()
    loc("#analysis-dimension").select_option("campaign")
    expect(loc(".aa-reply")).to_have_count(0)
    expect(loc("#grid tbody tr")).to_have_count(2)
    click("analysis-goals")
    loc("dialog [name=target]").fill("20.75")
    loc("dialog [name=clicks]").fill("25")
    submit()
    expect(loc(".aa-goals")).to_contain_text("20.75%")
    expect(loc("#analysis-dimension")).to_have_value("campaign")
    loc("#analysis-source").select_option("view|keyword|14 天")
    expect(loc(".aa-totals")).to_contain_text("$22.00")
    click("analysis-raw")
    expect(loc(".stats")).to_contain_text("$22.00")
    nav("adAnalysis")
    expect(loc("#analysis-source")).to_have_value("view|keyword|14 天")
    loc("#analysis-source").select_option("period|" + str(pid))
    expect(loc(".aa-totals")).to_contain_text("$26.00")
    loc("#analysis-dimension").select_option("search")
    click("analysis-raw")
    expect(loc(".heading")).to_contain_text("全部时间")
    nav("adAnalysis")
    expect(loc("#analysis-source")).to_have_value("period|" + str(pid))
    click("analysis-ask")
    expect(loc("dialog [name=share_terms]")).not_to_be_checked()
    loc("dialog [name=share_terms]").check()
    loc("dialog [name=confirm_cloud]").check()
    submit()
    expect(loc(".aa-reply")).to_contain_text("先核对归因")
    loc("#stores").select_option("2")
    expect(loc(".aa-caption")).to_contain_text("2026-01-01 至 2026-02-15")
    expect(loc(".aa-goals")).to_contain_text("30%")
    expect(loc(".aa-reply")).to_have_count(0)
    click("analysis-ask")
    expect(loc("dialog [name=confirm_cloud]")).to_have_count(0)
    submit()
    expect(loc(".aa-answer")).to_contain_text("Local answer")
    loc("#stores").select_option("3")
    expect(loc(".first")).to_contain_text("没有广告明细")
    expect(loc(".aa-reply")).to_have_count(0)
    click("analysis-import")
    expect(loc("dialog")).to_contain_text("导入广告报表")
    escape()
    loc("#stores").select_option("1")
    expect(loc(".switch strong")).to_have_text("Shop 1")
    nav("adAnalysis")
    expect(loc(".aa-goals")).to_contain_text("20.75%")
    expect(loc(".aa-totals")).to_contain_text("$76.00")
    click("calendar")
    loc("[data-action=period][data-v=today]").click()
    expect(loc(".first")).to_contain_text("没有广告明细")
    assert not errors, errors
    print(
        "Daily and period isolation, privacy opt-in, drill-down, downloads, store goals and date switching OK"
    )


if __name__ == "__main__":
    main(exercise)
