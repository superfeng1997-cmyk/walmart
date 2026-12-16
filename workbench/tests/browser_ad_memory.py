"""Exercise explicit advertising preferences against fake model transports and the demo."""

import secrets
from pathlib import Path

from browser_connections import ROOT, main
from playwright.sync_api import expect

GENERAL = "新品上架前 14 天先观察，核实归因窗口和库存后再建议否词。"
COST = "控费时先解释平均 CPC 的计算过程，再给出复查时间。"
LOCAL = "仅本机使用的偏好，优先列出需要核查库存的投放。"


def exercise(page, url, shots):
    errors, requests = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: requests.append(r.url) if r.url.endswith("/ad-analysis") else None)
    page.set_default_timeout(7000)
    loc = page.locator
    question = loc("#analysis-question")
    editor = loc("#am-text")
    preview = loc("#am-preview")
    model_answer = loc(".aa-answer")
    manager = loc(".am-manager")
    cards = loc(".am-card")
    check = loc("dialog [name=confirm_cloud]")
    form = loc("#analysis-chat")

    def click(key, scope=""):
        loc(f'{scope} [data-action="{key}"]:visible').first.click()

    def nav(name="adAnalysis"):
        loc(f'aside [data-v="{name}"]').click()

    def close():
        page.keyboard.press("Escape")
        expect(loc("dialog")).not_to_be_visible()

    def submit():
        loc("dialog [type=submit]").click()

    def post(path, body):
        response = page.request.post(url + "api/" + path, headers={"X-Harbor": "1"}, data=body)
        assert response.ok, (path, response.status)
        return response.json()

    def store_data(sid=1):
        return page.request.get(url + f"api/{sid}/report").json()["adMemory"]

    def sweep():
        for width in (320, 390, 720, 1030, 1440):
            page.set_viewport_size(dict(width=width, height=930))
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), width
            assert page.evaluate(
                """[...document.querySelectorAll('dialog[open],.aa-reply,.am-card,.am-editor,.ac-controls')].every(e=>e.scrollWidth<=e.clientWidth)"""
            ), width

    def shot(name):
        if not shots:
            return
        Path(shots).mkdir(exist_ok=True, parents=True)
        page.mouse.move(0, 0)
        page.screenshot(
            path=str(Path(shots) / (name + ".png")),
            animations="disabled",
            style="#toast{visibility:hidden}",
        )

    def remember_from_draft(text):
        before = len(requests)
        question.fill("请记住：" + text)
        expect(form.locator("[type=submit]")).to_contain_text("保存记忆")
        expect(form.locator(".am-local")).to_be_visible()
        question.press("Enter")
        expect(editor).to_have_value(text)
        assert len(requests) == before
        submit()
        expect(loc("dialog")).not_to_be_visible()
        expect(question).to_have_value("")
        assert len(requests) == before

    def add(text, focus="all", local=False):
        click("analysis-memory-add", "dialog")
        editor.fill(text)
        loc("dialog [name=focus]").select_option(focus)
        if local:
            loc("dialog [name=local_only]").check()
        submit()
        expect(manager).to_contain_text(text)

    # The isolated HTML sample never calls a server and holds only temporary rules.
    page.set_content((ROOT / "demo.html").read_text())
    nav()
    click("analysis-example")
    question.fill("请记住新品前两周先观察")
    expect(form.locator("[type=submit]")).to_contain_text("保存记忆")
    question.press("Enter")
    expect(editor).to_have_value("新品前两周先观察")
    close()
    question.fill("记住了哪些内容？")
    expect(form.locator("[type=submit]")).to_contain_text("发送追问")
    question.fill("可填写一条规则")
    click("analysis-memory-draft")
    expect(editor).to_have_value("可填写一条规则")
    close()
    expect(question).to_have_value("可填写一条规则")
    remember_from_draft(GENERAL)
    expect(loc(".am-context")).to_contain_text("下次解读")
    click("analysis-memory", ".aa-reply")
    expect(manager).to_contain_text("当前页面")
    add(COST, "cost")
    sweep()
    close()
    nav("home")
    nav()
    click("analysis-example")
    expect(loc(".am-context summary")).to_contain_text("1 条")
    loc(".am-context summary").click()
    expect(loc(".am-context")).to_contain_text(GENERAL)
    expect(loc(".am-context")).not_to_contain_text(COST)
    question.fill("应如何判断这组投放？")
    question.press("Enter")
    click("analysis-memory-question")
    expect(editor).to_have_value("应如何判断这组投放？")
    close()
    assert not requests and not errors, (requests, errors)
    print("Standalone memory creation, navigation and focus matching OK", flush=True)

    page.goto(url)
    post("setup", dict(name="记忆演示", password=secrets.token_hex(24), demo=True))
    post("stores", dict(name="第二家演示店"))
    post(
        "1/connections/model",
        dict(
            action="enable",
            provider="openai",
            api_key=secrets.token_hex(),
            name="memory-test",
            confirm_cost=True,
        ),
    )
    page.reload()
    nav()
    click("analysis-ask")
    expect(preview).to_have_count(0)
    first = "以后先列最重要的三项，再给出具体计算过程。"
    loc("dialog [name=question]").fill(first)
    check.check()
    submit()
    expect(model_answer).to_have_count(1)
    # This local command does not require a cloud call or reuse a prior approval.
    remember_from_draft(GENERAL)
    expect(form.locator("[name=confirm_cloud]")).not_to_be_checked()
    expect(model_answer).to_have_count(1)
    expect(store_data_text := loc(".aa-reply .am-button")).to_contain_text("1")
    assert store_data()["items"][0]["text"] == GENERAL
    click("analysis-memory-question")
    expect(editor).to_have_value(first)
    sweep()
    shot("memory-editor")
    submit()
    expect(store_data_text).to_contain_text("2")
    click("analysis-memory-answer")
    assert "[A01]" in editor.input_value()
    submit()
    expect(loc("dialog .errorbox")).to_contain_text("编号")
    editor.fill(COST)
    loc("dialog [name=focus]").select_option("cost")
    submit()
    expect(store_data_text).to_contain_text("3")
    expect(model_answer).to_have_count(1)
    click("analysis-memory", ".aa-reply")
    add(LOCAL, "all", True)
    expect(cards).to_have_count(4)
    expect(cards.last).to_contain_text("仅本机")
    sweep()
    shot("memories")
    page.set_viewport_size(dict(width=390, height=920))
    shot("memories-mobile")
    page.set_viewport_size(dict(width=1440, height=930))
    close()
    assert not page.evaluate("JSON.stringify([localStorage,sessionStorage]).includes('新品上架')")
    assert len(requests) == 1
    # The new notes are not silently added to a conversation that had no memory.
    question.fill("本次分析沿用哪些规则？")
    form.locator("[name=confirm_cloud]").check()
    question.press("Enter")
    expect(model_answer).to_have_count(2)
    expect(model_answer.last).not_to_contain_text(GENERAL)
    page.reload()
    nav()
    expect(model_answer).to_have_count(0)
    expect(loc(".heading .am-button")).to_contain_text("4")
    click("analysis-ask")
    use = preview.locator("input")
    expect(use).to_be_checked()
    expect(preview).to_contain_text("使用 2 条")
    expect(preview).to_contain_text("已排除")
    use.uncheck()
    loc("dialog [name=focus]").select_option("terms")
    expect(use).not_to_be_checked()
    use.check()
    check.check()
    loc("dialog [name=focus]").select_option("cost")
    expect(check).not_to_be_checked()
    expect(preview).to_contain_text("使用 3 条")
    preview.locator("summary").click()
    expect(preview).to_contain_text(GENERAL)
    expect(preview).to_contain_text(COST)
    expect(preview).not_to_contain_text(LOCAL)
    sweep()
    shot("memory-preview")
    check.check()
    submit()
    expect(model_answer).to_contain_text(COST)
    expect(model_answer).to_contain_text(GENERAL)
    expect(model_answer).not_to_contain_text(LOCAL)
    expect(form).to_contain_text("3 条本店记忆原文")
    loc(".am-context summary").click()
    loc(".aa-reply").evaluate('e=>e.scrollIntoView({block:"center"})')
    shot("memory-in-use")
    question.fill("请按我的偏好分析。")
    form.locator("[name=confirm_cloud]").check()
    question.press("Enter")
    expect(model_answer).to_have_count(2)
    expect(model_answer.last).to_contain_text(GENERAL)
    expect(model_answer.last).to_contain_text(COST)

    # Revoking one rule leaves the completed transcript readable but excludes old context.
    click("analysis-memory", ".aa-reply")
    click("analysis-memory-edit", "dialog")
    submit()
    expect(manager).to_be_visible()
    expect(form).to_have_count(1)
    click("analysis-memory-toggle", "dialog")
    expect(cards.first).to_contain_text("已停用")
    close()
    expect(form).to_have_count(0)
    expect(loc(".aa-reply")).to_contain_text("已停止追问")
    expect(model_answer).to_have_count(2)
    click("analysis-ask")
    expect(preview).to_contain_text("使用 1 条")
    check.check()
    use.uncheck()
    expect(check).not_to_be_checked()
    check.check()
    submit()
    expect(model_answer).to_have_count(1)
    expect(model_answer).not_to_contain_text(first)
    expect(model_answer).not_to_contain_text(GENERAL)
    click("analysis-memory", ".aa-reply")
    click("analysis-memory-edit", "dialog")
    edited = "优先复核花费最高的活动，<img src=x onerror='alert(1)'>"
    editor.fill(edited)
    submit()
    expect(cards.first).to_contain_text("已停用")
    expect(cards.first).to_contain_text(edited)
    expect(cards.locator("img")).to_have_count(0)
    click("analysis-memory-toggle", "dialog")
    expect(cards.first).to_contain_text("已启用")
    click("analysis-memory-delete", "dialog")
    close()
    assert len(store_data()["items"]) == 4
    click("analysis-memory", ".aa-reply")
    click("analysis-memory-delete", "dialog")
    submit()
    expect(cards).to_have_count(3)
    assert edited not in str(store_data())
    close()
    loc("#stores").select_option("2")
    expect(loc(".first")).to_contain_text("没有广告明细")
    expect(loc(".heading .am-button")).to_contain_text("0")
    click("analysis-memory", ".heading")
    expect(manager).not_to_contain_text(first)
    add("本店按每周汇总展示。")
    assert len(store_data(2)["items"]) == 1
    close()
    post("1/connections/model", dict(action="enable", provider="ollama", name="test:1b"))
    loc("#stores").select_option("1")
    expect(loc(".heading .am-button")).to_contain_text("3")
    page.reload()
    nav()
    click("analysis-ask")
    expect(preview).to_contain_text("使用 2 条")
    expect(check).to_have_count(0)
    submit()
    expect(model_answer).to_contain_text(LOCAL)
    expect(model_answer).not_to_contain_text(COST)
    expect(model_answer).not_to_contain_text("本店按每周汇总")
    assert not errors, errors
    print(
        "Local and cloud rule selection, revocation, per-shop isolation, opt-out and persistence OK"
    )


if __name__ == "__main__":
    main(exercise)
