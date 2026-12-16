"""Check desktop launches, a busy port, and explicit exit in an isolated local browser."""

import argparse
import os
import secrets
import socket
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
# Simulate pythonw's missing streams and intercept only the system browser hand-off.
LAUNCH = """
import os, runpy, sys, webbrowser
from pathlib import Path
def capture(url):
    with (Path(os.environ["HARBOR_DATA"]) / "urls").open("a") as f:
        print(url, file=f)
    return True
webbrowser.open = capture
sys.stdin = sys.stdout = sys.stderr = None
runpy.run_path("start.py", run_name="__main__")
"""


class OtherService(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


def exercise(args, browser, directory, port, procs):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WM_", "HARBOR_"))}
    env["HARBOR_DATA"] = directory
    log = Path(directory) / "urls"
    errors = []
    context = browser.new_context(viewport={"width": 1420, "height": 940})
    context.on("page", lambda page: page.on("pageerror", lambda e: errors.append(str(e))))

    def launch():
        p = subprocess.Popen(
            [args.python, "-c", LAUNCH, "--background", "--port", str(port)], env=env, cwd=ROOT
        )
        procs.append(p)
        return p

    def urls(n):
        for _ in range(180):
            if log.exists() and len(lines := log.read_text().splitlines()) >= n:
                return lines
            time.sleep(0.08)
        raise AssertionError("Launcher did not dispatch browser")

    def shot(name):
        if args.shots:
            path = Path(args.shots)
            path.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=path / f"desktop-{name}.png")

    # Competing launches must create one server, even while the preferred port is busy.
    launch()
    launch()
    first, second = urls(2)
    assert first == second and first.startswith("http://127.0.0.1:")
    assert first != f"http://127.0.0.1:{port}"
    for _ in range(75):
        if any(p.poll() is not None for p in procs):
            break
        time.sleep(0.05)
    assert [p.poll() for p in procs].count(0) == 1
    server = next(p for p in procs if p.poll() is None)
    page = context.new_page()
    page.goto(first)
    password = secrets.token_urlsafe(18)
    page.locator("#setup [name=name]").fill("店长")
    page.locator("#setup [name=password]").fill(password)
    page.locator("#setup [type=submit]").click()
    expect(page.locator(".profile")).to_be_visible()
    page.close()
    assert server.poll() is None
    assert launch().wait(timeout=15) == 0
    assert urls(3) == [first] * 3
    page = context.new_page()
    page.goto(first)
    other = context.new_page()
    other.goto(first)
    expect(other.locator(".profile")).to_be_visible()
    page.bring_to_front()
    page.locator(".profile").click()
    expect(page.locator("[data-action=logout]")).to_be_visible()
    shot("profile")
    page.locator("[data-action=shutdown]").click()
    expect(page.locator("#shutdown")).to_contain_text("店铺数据")
    shot("confirm")
    page.get_by_role("button", name="取消", exact=True).click()
    assert page.request.get(first + "/api/session").json()["canShutdown"]
    page.set_viewport_size({"width": 360, "height": 750})
    page.locator(".profile").click()
    page.locator("[data-action=shutdown]").click()
    assert page.locator("#modal").evaluate("d => d.scrollWidth <= d.clientWidth")
    shot("mobile")
    page.locator("#shutdown [type=submit]").click()
    for tab in (page, other):
        expect(tab.locator(".stopped")).to_contain_text("已退出 Harbor 工作台")
        expect(tab.locator(".profile")).to_have_count(0)
    shot("stopped")
    assert server.wait(timeout=12) == 0
    with socket.socket() as sock:
        sock.settimeout(1)
        assert sock.connect_ex(("127.0.0.1", int(first.rsplit(":", 1)[1]))) != 0
    assert page.request.head(f"http://127.0.0.1:{port}").status == 200
    restarted = launch()
    new_url = urls(4)[-1]
    page.goto(new_url)
    page.locator("#login [name=name]").fill("店长")
    page.locator("#login [name=password]").fill(password)
    page.locator("#login [type=submit]").click()
    expect(page.locator(".profile")).to_be_visible()
    assert page.evaluate("R.products.length") == 64
    page.locator(".profile").click()
    page.locator("[data-action=shutdown]").click()
    page.locator("#shutdown [type=submit]").click()
    expect(page.locator(".stopped")).to_be_visible()
    assert restarted.wait(timeout=10) == 0
    assert not errors, errors
    print("Concurrent launch, occupied port, browser reopen, two-tab exit and restart passed.")


def main(args):
    with (
        tempfile.TemporaryDirectory() as directory,
        ThreadingHTTPServer(("127.0.0.1", 0), OtherService) as other,
        sync_playwright() as p,
    ):
        threading.Thread(target=other.serve_forever, daemon=True).start()
        browser = p.chromium.launch(executable_path=args.chromium)
        processes = []
        try:
            exercise(args, browser, directory, other.server_port, processes)
            page = browser.new_page()
            page.set_content((ROOT / "demo.html").read_text(encoding="utf-8"))
            page.locator(".profile").click()
            expect(page.locator("#modal")).to_contain_text("离线演示")
            expect(page.locator("[data-action=shutdown]")).to_have_count(0)
        finally:
            for proc in processes:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=10)
            browser.close()
            other.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--python", default=".venv/bin/python")
    parser.add_argument("--chromium")
    parser.add_argument("--shots")
    main(parser.parse_args())
