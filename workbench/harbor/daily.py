"""CT daily units. API snapshots never mutate the accounting ledger."""

import json
from collections import defaultdict
from datetime import datetime, timedelta

from .db import CT, daylist, rows, stamp, today
from .demo import CATALOG
from .imports import Invalid
from .marketplace import Marketplace

DEMO_GROUPS = {item[0]: item[1] for item in CATALOG}


def fetch_snapshot(sid, history=False):
    """Fetch aggregate quantities. The caller chooses whether to persist the snapshot."""
    now = today()
    stop = now - timedelta(days=1) if history else now
    size = 15 if history else 1
    start = stop - timedelta(days=size - 1)
    days = daylist(start, stop)
    captured = stamp()
    counts = {d: defaultdict(int) for d in days}
    data = Marketplace(sid).fetch(
        "orders", size, through=stop if history else None, quantities_only=True
    )
    for r in data:
        if r["day"] not in counts:
            raise Invalid("订单日期超出请求范围，保留原有快照，请核对美国中部时间。")
        if r["units"]:
            counts[r["day"]][r["sku"]] += r["units"]
    if today() != now:
        raise Invalid("中部时间已跨日，请重新刷新")
    return now, captured, counts


def capture(db, sid, history=False):
    """Refresh complete dates independently. Retain the last good snapshot on failure."""
    now, captured, counts = fetch_snapshot(sid, history)
    db.executemany(
        """INSERT INTO sales_cache VALUES(?,?,?,?)
        ON CONFLICT(store,day) DO UPDATE SET at=excluded.at,counts=excluded.counts
        WHERE sales_cache.at<=excluded.at""",
        [
            (sid, d, captured, json.dumps(values, ensure_ascii=False))
            for d, values in counts.items()
        ],
    )
    db.execute(
        "DELETE FROM sales_cache WHERE store=? AND day<?",
        (sid, (now - timedelta(days=15)).isoformat()),
    )
    db.commit()


def daily_sales(db, store, source="local", *, transient=None):
    """A missing date is unknown. A present date with no units for a SKU is zero."""
    sid = store["id"]
    now = today()
    dates = daylist(now - timedelta(days=15), now)[::-1]
    if source not in {"local", "api"} or (store["demo"] and source == "api"):
        raise Invalid("无此销量数据源")
    products = {}
    names = {}
    for p in rows(
        db,
        """SELECT p.sku,p.title,p.icon,v.parent,v.parent_title,v.source AS assignment
                       FROM products p LEFT JOIN variants v ON p.store=v.store AND p.sku=v.sku
                       WHERE p.store=? ORDER BY p.sku""",
        sid,
    ):
        if store["demo"] and p["assignment"] is None and p["icon"] in DEMO_GROUPS:
            # Older demonstration databases predate the mapping table.
            p.update(parent="HB-" + p["icon"].upper(), parent_title=DEMO_GROUPS[p["icon"]])
        if p["parent_title"] and p["parent"]:
            names[p["parent"]] = p["parent_title"]
        products[p["sku"]] = p
    params = (sid, dates[-1], dates[0])
    daily = {}
    meta = {}
    if source == "api":
        snapshots = list(
            db.execute(
                "SELECT day,at,counts FROM sales_cache WHERE store=? AND day BETWEEN ? AND ?",
                params,
            )
        )
        for d, (at, counts) in (transient or {}).items():
            if d in dates:
                snapshots.append((d, at, json.dumps(counts)))
        for d, at, counts in sorted(snapshots, key=lambda row: row[1]):
            # Yesterday's mid-day snapshot is not a full prior day.
            if d < dates[0] and datetime.fromisoformat(at).astimezone(CT).date().isoformat() <= d:
                continue
            daily[d] = json.loads(counts)
            meta[d] = dict(source="api", at=at)
            for sku in daily[d]:
                if sku not in products:
                    products[sku] = dict(
                        sku=sku, title="未入目录", parent=None, unknown=True, icon=None
                    )
    else:
        for d, sku, n in db.execute(
            """SELECT day,sku,
            sum(CASE WHEN status='Cancelled' THEN 0 ELSE units END) FROM orders
            WHERE store=? AND day BETWEEN ? AND ? GROUP BY day,sku""",
            params,
        ):
            daily.setdefault(d, {})[sku] = n
            meta[d] = dict(source="local", at=None)
        for d, at, src in db.execute(
            "SELECT day,at,source FROM order_imports WHERE store=? AND day BETWEEN ? AND ?", params
        ):
            if d in daily:
                meta[d] = dict(source=src, at=at)
        if store["demo"]:
            # The demo is static. Do not make an old fixture appear current.
            for d in daily:
                meta[d] = dict(source="demo", at=None)

    def series(sku):
        return [daily[d].get(sku, 0) if d in daily else None for d in dates]

    def sums(children):
        return [
            sum(c["units"][i] for c in children) if d in daily else None
            for i, d in enumerate(dates)
        ]

    def priority(item):
        return (-(item["units"][0] or 0), -sum(n or 0 for n in item["units"][1:]), item["sku"])

    groups = {}
    for sku, p in products.items():
        p["units"] = series(sku)
        parent = p.get("parent")
        if parent:
            group = groups.setdefault(
                ("group", parent),
                dict(sku=parent, title=names.get(parent, parent), children=[], icon=p.get("icon")),
            )
            group["children"].append(p)
        else:
            groups["single", sku] = dict(p, children=[])
    for g in groups.values():
        if g["children"]:
            g["children"].sort(key=priority)
            g["units"] = sums(g["children"])
    return dict(
        dates=dates,
        source="demo" if store["demo"] else source,
        meta=[meta.get(d) for d in dates],
        groups=sorted(groups.values(), key=priority),
        units=sums(products.values()),
        skuCount=len(products),
    )
