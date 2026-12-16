"""Exercise actual browser uploads and private brief controls without third-party access."""

import secrets
from pathlib import Path

from browser_connections import main
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from playwright.sync_api import expect


def exercise(page, url, shots):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(9000)
    loc = page.locator

    def click(name):
        loc(f'[data-action="{name}"]:visible').first.click()

    def nav(key):
        loc(f'aside [data-v="{key}"]').click()

    def submit():
        loc("dialog button[type=submit]").click()

    def shot(k):
        if shots:
            Path(shots).mkdir(exist_ok=True, parents=True)
            page.mouse.move(0, 0)
            page.evaluate("scrollTo(0,0)")
            page.screenshot(
                path=str(Path(shots) / (k + ".png")),
                animations="disabled",
                style="#toast{visibility:hidden}",
            )

    def sweep(prefix):
        for w in [320, 390, 768, 1150, 1440]:
            page.set_viewport_size(dict(width=w, height=1000))
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (prefix, w)
            if loc("dialog[open]").count():
                assert loc("dialog").evaluate("(d)=>d.scrollWidth<=d.clientWidth"), (
                    prefix,
                    w,
                    "modal",
                )
            if w == 390:
                shot(prefix + "-mobile")

    def upload(file):
        loc("#import:visible input").set_input_files(
            dict(name="report.csv", mimeType="text/csv", buffer=file.encode("utf-8-sig"))
        )
        loc("#import:visible button").click()
        expect(loc("#report-match")).to_be_visible()

    page.goto(url)
    loc("#setup [name=name]").fill("测试管理员")
    loc("#setup [name=password]").fill(secrets.token_hex(24))
    loc("#setup button").click()
    nav("ai")
    click("brief-settings")
    expect(loc("#brief-settings [name=metrics]")).to_have_count(27)
    expect(loc("#brief-settings [value=overdue]")).to_have_count(0)
    loc("[name=metrics][value=spend]").check()
    loc("[name=metrics][value=roas]").check()
    loc("[name=sections][value=unpub]").uncheck()
    sweep("brief-picker")
    shot("brief-picker")
    submit()
    expect(loc(".brief-advice")).to_have_count(4)
    expect(loc("[data-action=follow]")).to_have_count(0)
    expect(loc(".brief-tiles")).to_contain_text("广告花费")
    click("brief-add")
    loc("#brief-edit [name=label]").fill("每单广告费")
    loc("#brief-edit [name=rule]").select_option("gt")
    loc("#brief-edit [name=threshold]").fill("2")
    expect(loc("#brief-result")).to_contain_text("广告花费 ÷ 有效订单")
    shot("formula")
    submit()
    formula = loc(".brief-tile").filter(has_text="每单广告费")
    expect(formula).to_be_visible()
    expected = page.evaluate("usd(R.total.spend/R.total.orders)")
    expect(formula.locator("strong")).to_have_text(expected)
    click("brief-add")
    loc("#brief-edit [name=label]").fill("样品寄送")
    loc("#brief-edit [name=op]").select_option("number")
    loc("#brief-edit [name=entry]").fill("12")
    loc("#brief-edit [name=unit]").fill("件")
    submit()
    expect(loc(".brief-tiles")).to_contain_text("12 件")
    click("brief-add")
    loc("#brief-edit [name=label]").fill("新品进展")
    loc("#brief-edit [name=op]").select_option("note")
    loc("#brief-edit textarea").fill("两款台灯已完成拍摄，周五核对主图和标题。")
    submit()
    expect(loc(".brief-note")).to_contain_text("主图和标题")
    sweep("brief")
    shot("brief")
    with page.expect_download() as download:
        click("brief-export")
    data = download.value.path().read_text(encoding="utf-8-sig")
    assert "新品进展" in data and expected in data and "主图和标题" in data
    click("calendar")
    loc('#period [data-v="7"]').click()
    expect(loc(".brief-note")).to_contain_text("尚未填写")
    expect(loc(".brief-tiles")).not_to_contain_text("12 件")
    page.reload()
    nav("ai")
    expect(loc(".brief-note")).to_contain_text("主图和标题")
    formula.locator("button").click()
    loc("#brief-edit [name=label]").fill("每单投放成本")
    submit()
    expect(loc(".brief-tiles")).to_contain_text("每单投放成本")
    loc(".brief-note button").click()
    click("brief-remove")
    submit()
    expect(loc(".brief-note")).to_have_count(0)
    print(
        "Custom metrics, edit/remove, draft entries, export, switch period, reload OK", flush=True
    )

    nav("ads")
    shot("ads")
    loc(".ad-entry [data-v=connections]").click()
    expect(loc("#connect-advertising [name=token]")).to_be_disabled()
    loc("#connect-advertising [data-action=newstore]").click()
    loc("#newstore input").fill("美国站 · 体验店")
    submit()
    expect(loc("#connect-advertising [name=token]")).to_be_enabled()
    sweep("ad-api")
    shot("ad-api")
    form = loc("#connect-advertising")
    token = secrets.token_hex(24)
    form.locator("[name=advertiser_id]").fill("12345678")
    form.locator("[name=consumer_id]").fill(secrets.token_hex(18))
    form.locator("[name=token]").fill(token)
    pem = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    form.locator("input[type=file]").set_input_files(
        dict(name="temp.pem", mimeType="application/octet-stream", buffer=pem)
    )
    form.locator("[type=submit]").click()
    active = loc("#ads-connection .active-connection")
    expect(active).to_contain_text("2026-01-02")
    assert token not in page.content() and token not in page.evaluate(
        "JSON.stringify([session,sessionStorage,localStorage])"
    )
    click("connect-advertiser")
    submit()
    expect(loc("dialog")).to_contain_text("1 个活动")
    page.keyboard.press("Escape")
    active.locator("[data-action=connect-check]").click()
    submit()
    expect(loc("dialog")).not_to_be_visible()
    active.locator("[data-action=connect-disconnect]").click()
    submit()
    expect(active).to_have_count(0)
    nav("data")
    click("report-catalog")
    expect(loc(".report-index")).to_contain_text("WFS Customer Returns Report")
    expect(loc(".report-index")).to_contain_text("Recon Report")
    sweep("guide")
    shot("guide")
    with page.expect_download() as download:
        click("report-export")
    assert "WFS_ORDERS" in download.value.path().read_text(encoding="utf-8-sig")
    if shots:
        download.value.save_as(Path(shots) / "reports.csv")
    page.keyboard.press("Escape")
    loc("#kind").select_option("products")
    upload(
        "Item ID,SKU,Product Name,Price,Published Status\n9090001,HB-01,Lamp,35.99,PUBLISHED\n9090002,HB-02,Chair,49.99,PUBLISHED"
    )
    submit()
    expect(loc("#commit")).to_be_visible()
    submit()
    expect(loc("#view")).to_contain_text("WALMART · Item Report")
    nav("ads")
    click("report-ads")
    expect(loc("dialog")).to_contain_text("Item Performance")
    shot("ad-import")
    day = page.evaluate("R.end")
    raw = (
        "Date,Campaign ID,Item ID,Clicks,Ad Spend,Total Attributed Sales (14 Days),Total Attributed Sales (30 Days)\n"
        + f"{day},5100,9090001,38,$15.50,$71.98,$99.50\n{day},5101,9090003,17,$6.50,$49.99,$49.99"
    )
    upload(raw)
    expect(loc("#report-match [name=map_attributed]")).to_have_value("")
    loc("#report-match [name=map_attributed]").select_option("5")
    sweep("match")
    shot("match")
    submit()
    loc("[name=bind_9090003]").select_option("HB-02")
    submit()
    expect(loc("#commit")).to_be_visible()
    expect(loc(".report-summary")).to_contain_text("$22.00")
    expect(loc(".report-summary")).to_contain_text("$121.97")
    sweep("preview")
    shot("preview")
    submit()
    expect(loc(".stats")).to_contain_text("$22.00")
    expect(loc("#grid")).to_contain_text("HB-01")
    click("report-ads")
    upload(
        "Date,Campaign ID,Keyword,Clicks,Ad Spend,Total Attributed Sales (14 Days)\n"
        + f"{day},5100,desk lamp,35,14.25,58.95"
    )
    expect(loc("#report-match [name=purpose]")).to_have_value("analysis")
    submit()
    expect(loc(".report-summary")).to_contain_text("独立分析")
    submit()
    expect(loc(".stats")).to_contain_text("$14.25")
    expect(loc("#grid")).to_contain_text("desk lamp")
    shot("breakdown")
    loc(".breakdown-tabs button").first.click()
    expect(loc(".stats")).to_contain_text("$22.00")
    expect(loc("#grid")).to_contain_text("HB-01")
    click("report-ads")
    upload(
        "Campaign Id,Ad Group Id,Item Id,SKU Id,Impressions,Clicks,Ad Spend,Orders,Total Attributed Sales,Units Sold\n5100,101,9090001,HB-01,1800,35,14.25,3,58.95,4"
    )
    expect(loc("#report-match [name=ad_range]")).to_have_value("all")
    submit()
    expect(loc(".report-summary")).to_contain_text("全部时间")
    submit()
    expect(loc("#ad-dimension")).to_be_visible()
    expect(loc(".stats")).to_contain_text("1,800")
    click("report-ads")
    upload(
        "Campaign Id,Ad Group Id,Item Id,Searched Keyword,Bidded Keyword,Match Type,Impressions,Clicks,Ad Spend,Orders,Total Attributed Sales,Units Sold\n"
        "5100,101,9090001,led desk lamp,lamp,broad,300,12,4.99,1,19.95,1\n"
        "5100,101,9090001,reading lamp,lamp,broad,500,15,7.25,2,39.00,3"
    )
    loc("#report-match [name=ad_range]").select_option("custom")
    click("report-copy-period")
    expect(loc("#report-match [name=period_end]")).to_have_value(day)
    loc("#report-match [name=ad_window]").select_option("14")
    sweep("range-match")
    shot("range-match")
    submit()
    expect(loc(".report-summary")).to_contain_text("$12.24")
    expect(loc(".report-summary")).to_contain_text("14 天")
    submit()
    expect(loc("#grid")).to_contain_text("led desk lamp")
    expect(loc("#grid")).to_contain_text("HB-01")
    expect(loc("#grid")).to_contain_text("broad")
    sweep("all-time")
    shot("all-time")
    loc("#ad-dimension").select_option("term")
    expect(loc("#grid")).to_contain_text("共 1 条")
    expect(loc("#grid")).to_contain_text("$12.24")
    with page.expect_download() as download:
        click("export")
    assert "12.24" in download.value.path().read_text(encoding="utf-8-sig")
    click("report-close-archive")
    expect(loc(".stats")).to_contain_text("$22.00")
    click("report-archive")
    expect(loc("#ad-dimension")).to_be_visible()
    nav("ai")
    expect(loc(".brief-tiles")).not_to_contain_text("每单投放成本")
    click("brief-settings")
    loc("[name=metrics][value=spend]").check()
    expect(loc("[name=ad_reports]")).to_have_count(2)
    for checkbox in loc("[name=ad_reports]").all():
        checkbox.check()
    submit()
    expect(loc('.brief-tile[data-indicator="spend"] strong')).to_have_text("—")
    expect(loc(".brief-summary")).to_contain_text("广告数据完整性")
    expect(loc(".brief-attachment")).to_have_count(2)
    with page.expect_download() as download:
        click("brief-export")
    data = download.value.path().read_text(encoding="utf-8-sig")
    assert "全部时间" in data and "Item Keyword Performance" in data and "$12.24" in data
    click("brief-ad")
    expect(loc("#ad-dimension")).to_be_visible()
    nav("ai")
    page.locator("#stores").select_option("1")
    expect(loc(".brief-tiles")).to_contain_text("每单投放成本")
    expect(loc(".brief-attachment")).to_have_count(0)
    assert not errors, errors
    print(
        "Signed test, advertiser check, sources, Item Report, matching, window selection and ad amounts OK"
    )


if __name__ == "__main__":
    main(exercise)
