"""Download and inspect each standard template in the local app and its portable demo."""

import csv
import io
import secrets
from pathlib import Path
from zipfile import ZipFile

from browser_connections import ROOT, main
from playwright.sync_api import expect


def exercise(page, url, shots):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    loc = page.locator
    page.set_default_timeout(10000)
    files = {p.name: p.read_bytes() for p in (ROOT / "templates").glob("*.csv")}
    assert len(files) == 9
    for demo in (True, False):
        if demo:
            page.set_content((ROOT / "demo.html").read_text(encoding="utf-8"))
        else:
            page.goto(url)
            loc("#setup [name=name]").fill("示例管理员")
            loc("#setup [name=password]").fill(secrets.token_hex(18))
            loc("#setup [name=demo]").uncheck()
            loc("#setup [name=store]").fill("美国站 · 体验店")
            loc("#setup button").click()
        loc("aside [data-v=data]").click()
        expect(loc("#kind option")).to_have_count(len(files))
        for name, content in files.items():
            k = Path(name).stem
            loc("#kind").select_option(k)
            expect(loc(".template-note")).to_contain_text("第二行是示例")
            with page.expect_download() as dl:
                loc("#view [data-action=template]").click()
            assert dl.value.suggested_filename == "Harbor-" + name
            assert dl.value.path().read_bytes() == content
            loc("#view [data-action=example]").click()
            header, sample = csv.reader(io.StringIO(content.decode("utf-8-sig")))
            assert loc(".example-fields code").all_text_contents() == header
            assert loc(".example-fields b").all_text_contents() == sample
            if k == "orders" and not demo:
                for w in (320, 390, 768, 1440):
                    page.set_viewport_size(dict(width=w, height=935))
                    assert loc("dialog").evaluate("(d)=>d.scrollWidth<=d.clientWidth")
                    if shots and w in (390, 1440):
                        user_dir = Path(shots)
                        user_dir.mkdir(exist_ok=True, parents=True)
                        page.mouse.move(0, 0)
                        page.screenshot(
                            path=str(user_dir / ("template-" + str(w) + ".png")),
                            animations="disabled",
                        )
            page.keyboard.press("Escape")
        with page.expect_download() as bundle:
            loc("[data-action=templates-all]:visible").first.click()
        with ZipFile(bundle.value.path()) as archive:
            assert {name: archive.read(name) for name in archive.namelist()} == files
        if shots and not demo:
            bundle.value.save_as(Path(shots) / "templates.zip")
        print(
            ("Offline" if demo else "Local") + " · all 9 CSV files, previews and ZIP match",
            flush=True,
        )
    loc("#kind").select_option("products")
    file_input = loc("#import input")
    source = files["products.csv"]
    for raw in (source, source + b"REAL-001,Lamp,24.00,PUBLISHED\n"):
        file_input.set_input_files(dict(name="products.csv", mimeType="text/csv", buffer=raw))
        loc("#import button").click()
        if raw == source:
            expect(loc("#toast")).to_contain_text("只有模板示例")
            expect(loc("#commit")).to_have_count(0)
        else:
            expect(loc("dialog")).to_contain_text("跳过 1 行")
            expect(loc("dialog")).to_contain_text("REAL-001")
            expect(loc("dialog")).not_to_contain_text("EXAMPLE-LAMP-001")
            loc("#commit button").click()
            expect(loc("#view")).to_contain_text("CSV · 商品目录")
            assert page.evaluate("R.products.map(p=>p.sku)") == ["REAL-001"]
    assert not errors, errors
    print("Preview rejects an unedited template, skips mixed example rows, saves only new data")


if __name__ == "__main__":
    main(exercise)
