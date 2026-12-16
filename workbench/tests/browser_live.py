"""Exercise the in-browser refresh cycle against a deterministic local sales feed."""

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

FIXTURE = """import sys
from unittest.mock import patch
import uvicorn

from harbor.app import app
from harbor.db import today
from datetime import timedelta
n=0
def fetch(kind,days,through,quantities_only):
 global n
 assert kind=="orders" and quantities_only
 if days==1:
  n+=1
  return [dict(day=today().isoformat(),sku="test",units=n*2)]
 else:
  return [dict(day=(through-timedelta(i)).isoformat(),sku="test",units=i+1) for i in range(days)]
with patch('harbor.app.ready',return_value=True),patch('harbor.daily.Marketplace.fetch',side_effect=fetch):
 uvicorn.run(app,port=int(sys.argv[1]),access_log=False)
"""
root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--chromium")
parser.add_argument("--python", default=".venv/bin/python")
args = parser.parse_args()
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
    browser = p.chromium.launch(executable_path=args.chromium)
    proc = subprocess.Popen(
        [args.python, "-c", FIXTURE, str(port)],
        cwd=root,
        env=dict(
            {k: v for k, v in os.environ.items() if not k.startswith(("WM_", "HARBOR_"))},
            HARBOR_DATA=tmp,
        ),
    )
    try:
        page = browser.new_page()
        page.on("pageerror", lambda err: print(err))
        url = f"http://127.0.0.1:{port}/"
        for _ in range(60):
            try:
                urllib.request.urlopen(url + "api/session", timeout=2).close()
                break
            except OSError:
                time.sleep(0.15)
        page.set_default_timeout(10000)
        page.clock.install()
        page.goto(url)
        page.locator("input[name=name]").fill("test")
        page.locator("input[name=password]").fill(secrets.token_urlsafe(18))
        page.locator("input[name=demo]").uncheck()
        page.locator("input[name=store]").fill("test US")
        page.locator("#setup button").click()
        page.locator("aside [data-v=daily]").click()
        page.locator("#daily-source").select_option("api")
        expect(page.locator(".board-bar")).to_contain_text("API 快照")
        page.locator("[data-action=daily-live]").click()
        expect(page.locator(".sum-row .now-col")).to_have_text("2")
        expect(page.locator(".sum-row td").nth(4)).to_have_text("120")
        expect(page.locator(".board-bar")).to_contain_text("每 5 分钟")
        page.clock.fast_forward(320000)
        expect(page.locator(".sum-row .now-col")).to_have_text("4")
        page.locator("[data-action=daily-live]").click()
        expect(page.locator(".board-bar")).to_contain_text("API 快照")
        page.clock.fast_forward(330000)
        expect(page.locator(".sum-row .now-col")).to_have_text("4")
        page.locator("[data-action=daily-refresh]").click()
        expect(page.locator(".sum-row .now-col")).to_have_text("6")
        print("Mock live daily refresh initial + 5min + stop + manual OK", flush=True)
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        browser.close()
