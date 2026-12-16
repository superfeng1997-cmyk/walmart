"""Read models shared by the dashboard, detail drawer and exports."""

import math
from collections import defaultdict
from datetime import timedelta

from .db import daylist, rows, today


def bucket():
    return dict(
        sales=0,
        units=0,
        goods=0,
        fees=0,
        refunds=0,
        spend=0,
        attributed=0,
        clicks=0,
        missing=0,
        orders=0,
        cancelled=0,
        net=0,
        unmatched=0,
    )


def add(to, delta):
    for k in bucket():
        to[k] += delta[k]


def finish(b, covered):
    b["pre"] = None if b["missing"] else b["sales"] - b["fees"] - b["goods"] - b["refunds"]
    b["profit"] = None if b["missing"] or not covered else b["pre"] - b["spend"]
    b["settled"] = (
        None
        if b["unmatched"] or b["missing"] or not covered
        else b["net"] - b["goods"] - b["spend"]
    )
    return b


def version(costs, day):
    return next((c for c in costs if c["effective"] <= day), None)


def fulfill(p, store, velocity, now):
    # Count only a dated inbound shipment within the planning horizon.
    target = store["lead"] + store["safety"] + store["cycle"]
    limit = (now + timedelta(days=target)).isoformat()
    stock = p["stock"]
    p.update(
        daily=round(velocity, 2),
        cover=None,
        buy=None,
        need=None,
        eligible=0,
        delayed=False,
        stale=bool(p["asof"] and p["asof"] < (now - timedelta(days=2)).isoformat()),
    )
    if stock is None:
        p["risk"] = "unknown"
        return
    if not velocity:
        p["risk"] = "idle" if stock else "empty"
        return
    cover = stock / velocity
    in_time = bool(p["eta"] and now.isoformat() <= p["eta"] <= limit)
    eligible = p["inbound"] if in_time else 0
    gap = bool(eligible and p["eta"] > (now + timedelta(days=int(cover))).isoformat())
    buy = max(0, math.ceil(velocity * target - 1e-8) - stock - eligible)
    if not stock:
        risk = "empty"
    elif gap or (cover < store["lead"] and (stock + eligible) / velocity < store["lead"]):
        risk = "urgent"
    elif buy:
        risk = "reorder"
    elif cover >= 120:
        risk = "excess"
    else:
        risk = "normal"
    p.update(
        cover=round(cover, 1),
        buy=buy,
        eligible=eligible,
        delayed=gap,
        risk=risk,
        need=(now + timedelta(days=int(cover))).isoformat() if cover < 3650 else None,
    )


def report(db, store, end, days, only=None):
    sid = store["id"]
    now = today()
    start = end - timedelta(days=days - 1)
    prev = start - timedelta(days=days)
    dates = daylist(start, end)
    prior = daylist(prev, start - timedelta(days=1))
    first = prior[0]
    last = dates[-1]
    covers = {
        r[0]
        for r in db.execute(
            "SELECT day FROM coverage WHERE store=? AND day BETWEEN ? AND ?",
            (sid, first, last),
        )
    }
    full = covers.issuperset(dates)
    prev_full = covers.issuperset(prior)
    bysku = {}
    for p in rows(db, "SELECT * FROM products WHERE store=? ORDER BY sku", sid):
        if only and only != p["sku"]:
            continue
        bysku[p["sku"]] = dict(p, costs=[], rivals=[], stats=bucket(), before=bucket())
    for c in rows(db, "SELECT * FROM costs WHERE store=? ORDER BY effective DESC", sid):
        if c["sku"] in bysku:
            bysku[c["sku"]]["costs"].append(c)
    rivals = set()
    for r in rows(db, "SELECT * FROM rivals WHERE store=? ORDER BY day DESC", sid):
        key = (r["sku"], r["rival"])
        if key not in rivals and r["sku"] in bysku:
            bysku[r["sku"]]["rivals"].append(r)
            rivals.add(key)
    # Demand always uses the last 30 completed CT calendar days, regardless of chart range.
    velocity = {
        r[0]: r[1] / 30
        for r in db.execute(
            "SELECT sku,sum(units) FROM orders WHERE store=? AND status!='Cancelled' AND day>=? AND day<? GROUP BY sku",
            (sid, (now - timedelta(days=30)).isoformat(), now.isoformat()),
        )
    }
    sku_days = defaultdict(bucket)
    po_sets = defaultdict(set)
    cancel_sets = defaultdict(set)
    details = []
    refunds = []
    ads = defaultdict(lambda: dict(spend=0, attributed=0, clicks=0))
    payouts = set()

    def within(table):
        sql = f"SELECT * FROM {table} WHERE store=? AND day BETWEEN ? AND ?"
        args = [sid, first, last]
        if only:
            sql += " AND sku=?"
            args.append(only)
        return db.execute(sql + " ORDER BY day DESC", args)

    for r in within("orders"):
        sku, d = r["sku"], r["day"]
        b = sku_days[sku, d]
        if d >= dates[0] and len(details) < 250:
            details.append(dict(r))
        if r["status"] == "Cancelled":
            cancel_sets[sku, d].add(r["po"])
            continue
        po_sets[sku, d].add(r["po"])
        sales, qty = r["sales"], r["units"]
        b["sales"] += sales
        b["units"] += qty
        c = version(bysku[sku]["costs"], d)
        if c is None:
            b["missing"] += qty
        else:
            b["goods"] += (c["purchase"] + c["freight"] + c["duty"]) * qty
            b["fees"] += (c["wfs"] + c["storage"]) * qty + (sales * c["fee"] + 5000) // 10000
    for r in within("refunds"):
        sku_days[r["sku"], r["day"]]["refunds"] += r["amount"]
        if r["day"] >= dates[0] and len(refunds) < 250:
            refunds.append(dict(r))
    for r in within("ads"):
        sku, d = r["sku"], r["day"]
        for k in ("spend", "clicks", "attributed"):
            sku_days[sku, d][k] += r[k]
            if d >= dates[0]:
                ads[sku, r["campaign"], r["term"]][k] += r[k]
    for r in within("payouts"):
        key = r["sku"], r["day"]
        payouts.add(key)
        sku_days[key]["net"] += r["net"]

    daily = {d: bucket() for d in dates + prior}
    all_orders = defaultdict(set)
    cancels = defaultdict(set)
    for (sku, d), b in sku_days.items():
        good = po_sets[sku, d]
        cancelled = cancel_sets[sku, d]
        all_orders[d].update(good)
        cancels[d].update(cancelled)
        b["orders"] = len(good)
        b["cancelled"] = len(cancelled - good)
        if (b["units"] or b["refunds"]) and (sku, d) not in payouts:
            b["unmatched"] = 1
        add(bysku[sku]["stats" if d >= dates[0] else "before"], b)
        add(daily[d], b)
    for d, b in daily.items():
        b["orders"] = len(all_orders[d])
        b["cancelled"] = len(cancels[d] - all_orders[d])
        finish(b, d in covers)

    def summary(period, complete):
        total = bucket()
        for d in period:
            add(total, daily[d])
        return finish(total, complete)

    for sku, p in bysku.items():
        p["cost"] = version(p["costs"], now.isoformat())
        if not only:
            del p["costs"]
        p["rivals"].sort(key=lambda r: r["price"])
        fulfill(p, store, velocity.get(sku, 0), now)
        finish(p["stats"], full)
        finish(p["before"], prev_full)
    terms = [dict(sku=s, campaign=c, term=t, **vals) for (s, c, t), vals in ads.items()]
    earliest, latest = db.execute(
        "SELECT MIN(day),MAX(day) FROM orders WHERE store=?", (sid,)
    ).fetchone()
    return dict(
        earliest=earliest,
        latest=latest,
        shortHistory=not earliest or earliest > (now - timedelta(days=30)).isoformat(),
        start=dates[0],
        end=last,
        days=days,
        covered=sum(d in covers for d in dates),
        priorCovered=sum(d in covers for d in prior),
        total=summary(dates, full),
        before=summary(prior, prev_full),
        products=sorted(bysku.values(), key=lambda p: -p["stats"]["sales"]),
        daily=[dict(day=d, **daily[d]) for d in dates],
        orders=details,
        refunds=refunds,
        terms=sorted(terms, key=lambda a: -a["spend"]),
    )
