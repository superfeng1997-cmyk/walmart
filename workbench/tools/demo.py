"""Build a portable read-only demo using a newly created disposable workspace."""

import json
import os
import secrets
import sys
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from harbor.app import WEB, app
from harbor.db import today


def build(target):
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, HARBOR_DATA=folder):
        with TestClient(app, base_url="http://localhost", headers={"X-Harbor": "1"}) as c:
            c.post(
                "/api/setup",
                json=dict(name="演示管理员", password=secrets.token_urlsafe(40), demo=True),
            ).raise_for_status()
            session = c.get("/api/session").raise_for_status().json()
            session["ai"] = False
            assert len(session["stores"]) == 1 and session["stores"][0]["demo"]
            data = {"session": session, "reports": {}}
            for n in [7, 14, 30]:
                data["reports"][n] = (
                    c.get(f"/api/1/report?days={n}&end={today() - timedelta(days=1)}")
                    .raise_for_status()
                    .json()
                )

    def contents(f):
        return (WEB / f).read_text(encoding="utf-8")

    html = contents("index.html").replace("/web/mark.svg", "data:,")
    html = html.replace(
        '<link rel="stylesheet" href="/web/style.css" />', f"<style>{contents('style.css')}</style>"
    )
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    html = html.replace(
        '<script src="/web/art.js"></script>',
        f"<script>window.SAMPLE={payload}</script><script>{contents('art.js')}</script>",
    )
    html = html.replace(
        '<script src="/web/app.js"></script>', f"<script>{contents('app.js')}</script>"
    )
    html = html.replace(
        '<script src="/web/daily.js"></script>', f"<script>{contents('daily.js')}</script>"
    )
    if "/web/" in html:
        raise RuntimeError("Unexpected dependency on an external resource")
    target.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
