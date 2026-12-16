"""Build an offline date explorer from a new, disposable demonstration store."""

import gzip
import json
import os
import secrets
import sys
import tempfile
from base64 import b64encode
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from harbor.app import WEB, app
from harbor.db import connect, daylist
from harbor.metrics import report


def sample_data(client):
    session = client.get("/api/session").raise_for_status().json()
    session["ai"] = False
    assert len(session["stores"]) == 1 and session["stores"][0]["demo"]
    store = session["stores"][0]
    assert not store["ready"] and not store["marketplace"] and not store["model"]
    snapshot = client.get("/api/1/report?days=1").raise_for_status().json()
    base = {
        k: snapshot[k]
        for k in ("earliest", "latest", "shortHistory", "matrix", "members", "tasks", "log")
    }
    products = sorted(snapshot["products"], key=lambda p: p["sku"])
    for p in products:
        del p["stats"], p["before"]
    base["products"] = products
    history = []
    # Reuse the production accounting rules, including PO deduplication and per-line
    # rounding. Only the additive daily results need to be combined in the browser.
    with connect() as db:
        first = date.fromisoformat(base["earliest"])
        last = date.fromisoformat(session["today"])
        for day in daylist(first, last):
            r = report(db, store, date.fromisoformat(day), 1)
            stats = {p["sku"]: p["stats"] for p in r["products"]}
            history.append(
                dict(
                    day=day,
                    total=r["total"],
                    covered=r["covered"],
                    skus=stats,
                    terms=r["terms"],
                    orders=r["orders"],
                    refunds=r["refunds"],
                )
            )
    # Keep the portable file small without any external scripts or CDN.
    body = json.dumps(history, ensure_ascii=False, separators=(",", ":")).encode()
    archive = b64encode(gzip.compress(body, mtime=0)).decode("ascii")
    return dict(session=session, base=base, archive=archive)


def build(target):
    with (
        tempfile.TemporaryDirectory() as folder,
        patch.dict(os.environ, HARBOR_DATA=folder, HARBOR_MODEL=""),
    ):
        with TestClient(app, base_url="http://localhost", headers={"X-Harbor": "1"}) as c:
            c.post(
                "/api/setup",
                json=dict(name="演示管理员", password=secrets.token_urlsafe(40), demo=True),
            ).raise_for_status()
            data = sample_data(c)

    def contents(f):
        return (WEB / f).read_text(encoding="utf-8")

    html = contents("index.html").replace("/web/mark.svg", "data:,")
    html = html.replace(
        '<link rel="stylesheet" href="/web/style.css" />', f"<style>{contents('style.css')}</style>"
    )
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    reader = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
    html = html.replace(
        '<script src="/web/art.js"></script>',
        f"<script>window.SAMPLE={payload}</script><script>{reader}</script>"
        f"<script>{contents('art.js')}</script>",
    )
    for name in ("period.js", "daily.js", "connections.js", "app.js"):
        html = html.replace(
            f'<script src="/web/{name}"></script>', f"<script>{contents(name)}</script>"
        )
    if "/web/" in html:
        raise RuntimeError("Unexpected dependency on an external resource")
    target.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
