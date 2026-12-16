"""Walk the ChatGPT subscription UI with an isolated local mock and intercepted redirect."""

import secrets
from pathlib import Path

from browser_connections import ROOT, main
from playwright.sync_api import expect

FIXTURE = r"""
import sys,uvicorn
sys.path.insert(0,"tests")
from harbor.app import app
from codex_fixture import simulated_codex
with simulated_codex(installed=False,auto=True):
    uvicorn.run(app,port=int(sys.argv[1]),access_log=False)
"""


def exercise(page, url, shots):
    external = []
    errors = []
    posts = []
    loc = page.locator
    page.set_default_timeout(8500)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on(
        "request",
        lambda r: (
            posts.append(r.post_data_json)
            if r.method == "POST" and "/connections/model" in r.url
            else None
        ),
    )

    def route(request):
        dest = request.request.url
        if dest.startswith(url + "api/1/connections/codex/authorize?"):
            response = request.fetch(max_redirects=0)
            assert response.status == 303, response.status
            location = response.headers["location"]
            assert location.startswith("https://auth.openai.com/oauth/authorize?")
            assert "state=only-a-test" in location
            return request.fulfill(
                status=200, content_type="text/html", body="<title>Simulated authorization</title>"
            )
        if dest.startswith(url):
            return request.continue_()
        external.append(dest)
        return request.abort()

    page.context.route("**/*", route)

    def click(k, scope=""):
        loc(f'{scope} [data-action="{k}"]:visible').first.click()

    def nav(k):
        loc(f'aside [data-v="{k}"]').click()

    def post(path, body):
        response = page.request.post(url + "api/" + path, headers={"X-Harbor": "1"}, data=body)
        assert response.ok, (path, response.status)
        return response.json()

    def shot(name, card="#ai-connection"):
        if shots:
            Path(shots).mkdir(exist_ok=True, parents=True)
            page.mouse.move(0, 0)
            loc(card).screenshot(
                path=str(Path(shots) / (name + ".png")),
                animations="disabled",
                style="#toast{visibility:hidden}",
            )

    def sweep():
        for width in (320, 375, 390, 768, 1030, 1250, 1440):
            page.set_viewport_size(dict(width=width, height=950))
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), width
            assert loc("#ai-connection").evaluate("el=>el.scrollWidth<=el.clientWidth"), width

    card = loc("#ai-connection")
    select_tab = loc("#connect-model input[value=codex]")
    tab = loc("#codex-access")
    consent = loc("#connect-model [name=confirm_cost]")
    name = loc("#connect-model [name=name]")
    active = loc("#ai-connection .active-connection")
    page.set_content((ROOT / "demo.html").read_text())
    nav("connections")
    select_tab.check()
    expect(card).to_contain_text("查看登录步骤")
    expect(card.locator("[name=api_key]")).to_have_count(0)
    expect(tab).to_have_count(0)
    click("connect-guide", "#model-fields")
    expect(loc("dialog")).to_contain_text("ChatGPT 订阅")
    page.keyboard.press("Escape")
    sweep()
    assert not posts and not errors
    page.goto(url)
    owner = dict(name="模拟管理员", password=secrets.token_hex(18))
    post("setup", dict(owner, demo=True))
    post("stores", dict(name="美国站 · 第二店铺"))
    post("1/ad-memory", dict(version=0, action="add", rule=dict(text="新品前两周先核对归因窗口。")))
    post(
        "1/ad-memory",
        dict(version=1, action="add", rule=dict(text="仅本地可见的内部要求", local_only=True)),
    )
    page.reload()
    nav("connections")
    select_tab.check()
    expect(tab).to_contain_text("安装 Codex 组件")
    expect(card.locator("[name=api_key]")).to_have_count(0)
    sweep()
    shot("codex-install")
    click("connect-codex-install")
    expect(loc("dialog")).to_contain_text("@openai/codex")
    assert not loc("#connect-download").evaluate("el=>el.checkValidity()")
    loc("#connect-download [type=checkbox]").check()
    loc("#connect-download [type=submit]").click()
    expect(tab).to_contain_text("使用 ChatGPT 登录")
    sweep()
    shot("codex-login")
    if shots:
        page.set_viewport_size(dict(width=1440, height=1150))
        page.evaluate("scrollTo(0,0)")
        page.screenshot(
            path=str(Path(shots) / "codex-settings.png"),
            animations="disabled",
            style="#toast{visibility:hidden}",
        )
    page.set_viewport_size(dict(width=390, height=900))
    shot("codex-mobile")
    page.set_viewport_size(dict(width=1440, height=950))
    # A blocked pop-up leaves an explicit user-controlled retry and cancel path.
    page.evaluate("() => {window.realOpen=window.open;window.open=()=>null;}")
    click("connect-codex-login")
    expect(tab).to_contain_text("重新打开登录页")
    click("connect-codex-cancel")
    expect(tab).to_contain_text("使用 ChatGPT 登录")
    page.evaluate("() => {window.open=window.realOpen;}")
    with page.expect_popup() as popup:
        click("connect-codex-login")
    child = popup.value
    expect(child).to_have_title("Simulated authorization")
    assert child.evaluate("window.opener===null")
    child.close()
    expect(tab).to_contain_text("已登录 ChatGPT")
    expect(tab).to_contain_text("Plus")
    expect(tab).not_to_contain_text("API 费用")
    expect(name).to_have_value("example-chat")
    sweep()
    shot("codex-model")
    assert not loc("#connect-model").evaluate("el=>el.checkValidity()")
    consent.check()
    name.select_option("example-small")
    expect(consent).not_to_be_checked()
    click("connect-codex-refresh")
    expect(name).to_have_value("example-chat")
    consent.check()
    loc("#connect-model [type=submit]").click()
    expect(active).to_contain_text("ChatGPT 订阅")
    assert posts[-1]["provider"] == "codex" and "api_key" not in posts[-1]
    assert "only-a-test" not in page.content()
    assert "example@fixture.invalid" not in page.evaluate(
        "JSON.stringify([session,localStorage,sessionStorage])"
    )
    click("connect-check", "#ai-connection")
    expect(loc("dialog")).to_contain_text("Codex 用量")
    loc("#connect-change [type=submit]").click()
    expect(loc("dialog")).not_to_be_visible()
    loc("#stores").select_option("2")
    expect(active).to_have_count(0)
    select_tab.check()
    expect(tab).to_contain_text("使用 ChatGPT 登录")
    loc("#stores").select_option("1")
    expect(active).to_contain_text("example-chat")
    active.locator("[data-v=adAnalysis]").click()
    click("analysis-ask")
    expect(loc("dialog")).to_contain_text("Codex 用量")
    expect(loc("dialog")).not_to_contain_text("仅本地可见的内部要求")
    expect(loc("#am-preview")).to_contain_text("1 条")
    loc("dialog [name=question]").fill("请判断应该先检查哪组广告。")
    loc("dialog [name=confirm_cloud]").check()
    loc("#analysis-ask [type=submit]").click()
    expect(loc(".aa-answer")).to_contain_text("已应用本店规则")
    expect(loc("#analysis-chat")).to_contain_text("Codex 用量")
    loc("#analysis-question").fill("为什么要看归因窗口？")
    loc("#analysis-chat [name=confirm_cloud]").check()
    loc("#analysis-question").press("Enter")
    expect(loc(".aa-answer")).to_have_count(2)
    expect(loc(".aa-answer").last).to_contain_text("追问示例")
    expect(loc("#analysis-chat [name=confirm_cloud]")).not_to_be_checked()
    nav("ai")
    expect(loc("#ask")).to_contain_text("Codex 用量")
    loc("#ask [name=question]").fill("分析今天的库存情况")
    loc("#ask [name=confirm_cloud]").check()
    loc("#ask [type=submit]").click()
    expect(loc(".answer")).to_contain_text("简报示例")
    nav("connections")
    click("connect-disconnect", "#ai-connection")
    expect(loc("#connect-change")).to_contain_text("结束当前店铺的 Codex 登录")
    loc("#connect-change [type=submit]").click()
    expect(active).to_have_count(0)
    select_tab.check()
    expect(tab).to_contain_text("使用 ChatGPT 登录")
    assert not errors and not external, (errors, external)
    print(
        "Simulated Codex sign-in, no API key, consent, admin/store isolation, ads, memory, questions, disconnect and mobile layouts passed."
    )


if __name__ == "__main__":
    main(exercise, FIXTURE)
