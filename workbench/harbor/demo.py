"""Repeatable fictional WFS assortment, with a full period for comparisons."""

import math
import random
from datetime import timedelta

from .db import audit, daylist, today

CATALOG = [
    ("lamp", "LED 触控台灯", 3999, "desk lamp"),
    ("chair", "折叠露营椅", 5999, "camping chair"),
    ("bottle", "不锈钢保温杯", 2399, "travel tumbler"),
    ("bag", "轻量旅行双肩包", 4599, "daypack"),
    ("pan", "陶瓷不粘锅", 3599, "ceramic skillet"),
    ("plant", "陶瓷花盆套装", 2599, "planter set"),
    ("box", "可叠放收纳箱", 2899, "storage box"),
    ("headphones", "头戴式耳机", 4999, "wireless headphones"),
]
COLORS = ["岩灰", "暖白", "松绿", "沙色", "雾蓝", "夜黑", "浅紫", "陶土"]


def create_demo(db, owner):
    now = today()
    sid = db.execute("INSERT INTO stores(name,demo) VALUES('西岸家居 · US',1)").lastrowid

    def date(n):
        return (now + timedelta(days=n)).isoformat()

    calendar = daylist(now - timedelta(days=120), now)
    db.executemany("INSERT INTO coverage VALUES(?,?)", [(sid, d) for d in calendar])
    rng = random.Random(140)
    order = 310000
    for i in range(64):
        icon, title, base, term = CATALOG[i % 8]
        price = base + ((i // 8) % 3) * 200
        sku = f"HB-{icon[:2].upper()}-{1001 + i}"
        speed = round(12 / (1 + i * 0.17), 1)
        days = {
            0: 6,
            1: 78,
            2: 28,
            3: 85,
            4: 100,
            6: 0,
            9: 11,
            14: 3,
            21: 5,
            22: 190,
            40: 240,
        }.get(i, rng.randint(72, 108))
        inbound = round(speed * 30) if i % 4 == 2 else 0
        listing = "UNPUBLISHED" if i in (6, 58) else "PUBLISHED"
        db.execute(
            "INSERT INTO products VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                sid,
                sku,
                f"{title} · {COLORS[i // 8]}",
                price,
                round(speed * days),
                inbound,
                date(32) if inbound else None,
                date(0),
                listing,
                icon,
            ),
        )
        db.execute(
            "INSERT INTO variants VALUES(?,?,?,?,'demo')", (sid, sku, "HB-" + icon.upper(), title)
        )
        cost = round(price * (0.29 + rng.random() * 0.08))
        wfs = round(price * 0.14)
        db.execute(
            "INSERT INTO costs VALUES(?,?,?,?,?,?,?,?,?)",
            (sid, sku, calendar[0], cost, 180, 65, wfs, 35, 1500),
        )
        if i % 3 != 2:
            db.execute(
                "INSERT INTO rivals VALUES(?,?,?,?,?)",
                (
                    sid,
                    date(-i % 5 - 4),
                    sku,
                    "Elm & Co" if i % 2 else "Canyon Home",
                    price + (i % 7 - 2) * 100,
                ),
            )
        for j, d in enumerate(calendar):
            trend = 1 + 0.15 * math.sin(j * 0.29) + 0.08 * math.cos(j * 0.89) + 0.0015 * (j - 55)
            qty = max(0, round(speed * rng.uniform(0.52, 1.48) * trend))
            if (i in (6, 58) and j > 113) or (i == 50 and j > 89):
                qty = 0
            if i in (11, 20) and j > 106:
                qty = qty // 3
            net = 0
            for n in range(qty):
                order += 1
                cancel = rng.random() < 0.013
                state = (
                    "Cancelled"
                    if cancel
                    else "Created"
                    if j == 120
                    else "Shipped"
                    if j > 116
                    else "Delivered"
                )
                db.execute(
                    "INSERT INTO orders VALUES(?,?,?,?,?,?,?,?)",
                    (sid, str(order), "1", sku, d, 1, price, state),
                )
                if not cancel:
                    net += price - wfs - 35 - (price * 1500 + 5000) // 10000
            if qty and rng.random() < 0.035:
                loss = round(price * 0.80)
                db.execute(
                    "INSERT INTO refunds VALUES(?,?,?,?,?,?)",
                    (
                        sid,
                        "R" + str(order),
                        d,
                        sku,
                        loss,
                        "Damaged" if i % 2 else "Changed mind",
                    ),
                )
                net -= loss
            if j < 112 and qty:
                db.execute("INSERT INTO payouts VALUES(?,?,?,?)", (sid, d, sku, net - 3))
            spend = round(
                speed * price * (0.47 if i in (4, 16, 32) else 0.09) * rng.uniform(0.76, 1.26)
            )
            if i != 50 and (qty or i in (6, 11)):
                db.execute(
                    "INSERT INTO ads VALUES(?,?,?,?,?,?,?,?)",
                    (
                        sid,
                        d,
                        sku,
                        f"SP-{i + 1:02}",
                        term,
                        max(1, spend // 76),
                        spend,
                        0 if i in (6, 12, 35) else round(price * qty * 0.42),
                    ),
                )
    db.execute(
        "INSERT INTO tasks(store,sku,subject,owner,due,state,updated) VALUES(?,?,?,?,?,?,?)",
        (
            sid,
            "HB-LA-1001",
            "向供应商确认加急补货时间",
            owner,
            date(1),
            "doing",
            date(0),
        ),
    )
    audit(db, sid, "系统", "已载入 64 个模拟 SKU，不连接真实店铺")
    return sid
