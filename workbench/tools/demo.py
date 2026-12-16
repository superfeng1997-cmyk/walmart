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
        for k in ("earliest", "latest", "shortHistory", "matrix", "log", "adGoals", "adMemory")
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
        # Only fictional demo rows are bundled. Do not read local ad report files.
        terms = report(db, store, last, len(history))["terms"]
    periods = []
    for identifier, (name, label) in enumerate(session["adReports"].items(), 1):
        if name not in ("adItem", "itemKeyword"):
            continue
        by_sku = {p["sku"]: p for p in products}
        detail = []
        for i, original in enumerate(terms):
            if name == "itemKeyword" and i % 4 == 0:
                continue
            row = dict(original)
            sku = row["sku"]
            row.update(
                title=by_sku[sku]["title"],
                item=str(905000000 + i),
                group=str(1100 + i // 5),
                impressions=row["clicks"] * 53,
                orders=row["attributed"] // 3800,
                units=row["attributed"] // 3400,
                cart=row["clicks"] // 9,
                views=row["clicks"] * 2,
            )
            if name == "itemKeyword":
                row.update(search=row["term"] + " home", match="broad" if i % 2 else "phrase")
            else:
                row.pop("term")
            detail.append(row)
        summary = dict(
            title=label[0],
            report=name,
            window="14 天",
            start="",
            end="",
            all_time=True,
            raw=len(detail),
            id=identifier,
            sku_count=len({r["sku"] for r in detail}),
            search_count=len({r["search"] for r in detail if "search" in r}),
            unmatched=0,
            **{
                k: sum(r[k] for r in detail)
                for k in (
                    "clicks",
                    "impressions",
                    "orders",
                    "units",
                    "spend",
                    "attributed",
                    "views",
                    "cart",
                )
            },
        )
        periods.append(dict(summary, rows=detail))
    base["adPeriods"] = [{k: v for k, v in m.items() if k != "rows"} for m in periods]
    # Keep the portable file small without any external scripts or CDN.
    body = json.dumps(history, ensure_ascii=False, separators=(",", ":")).encode()
    archive = b64encode(gzip.compress(body, mtime=0)).decode("ascii")
    return dict(session=session, base=base, archive=archive, periods=periods)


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
    for name in (
        "period.js",
        "daily.js",
        "codex.js",
        "connections.js",
        "phone-setup.js",
        "ad-periods.js",
        "reports.js",
        "brief.js",
        "ad-metrics.js",
        "ad-memory.js",
        "ad-chat.js",
        "ad-analysis.js",
        "app.js",
    ):
        html = html.replace(
            f'<script src="/web/{name}"></script>', f"<script>{contents(name)}</script>"
        )
    if "/web/" in html:
        raise RuntimeError("Unexpected dependency on an external resource")
    target.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
