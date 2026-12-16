"""Explicit no-PII CSV schemas. Validate a whole batch before committing any rows."""

import csv
import io
import re
from datetime import date
from decimal import Decimal

from .db import today


class Invalid(ValueError):
    pass


# Columns in the primary key must not be editable through an upsert.
SPECS = {
    "products": (
        "商品目录",
        "sku,title,price,listing",
        "sku",
        "EXAMPLE-LAMP-001,LED Desk Lamp,40.00,PUBLISHED",
        "SKU、标题、美元标价、发布状态。更新目录不会覆盖库存。",
    ),
    "variants": (
        "父子体映射",
        "sku,parent,parent_title",
        "sku",
        "EXAMPLE-LAMP-001,EXAMPLE-LAMP,LED 触控台灯",
        "子 SKU、父体编号、父体名称。同一组使用相同编号。父体编号和名称均留空可解除关联。手动映射优先于 API。",
    ),
    "stock": (
        "WFS 库存",
        "sku,stock,inbound,eta,asof",
        "sku",
        "EXAMPLE-LAMP-001,60,40,2026-01-20,2026-01-05",
        "可售数、在途数、预计可售日、快照日。在途为 0 时到货日留空。",
    ),
    "costs": (
        "成本版本",
        "sku,effective,purchase,freight,duty,wfs,storage,fee",
        "sku,effective",
        "EXAMPLE-LAMP-001,2026-01-01,12.00,2.00,1.00,6.00,1.00,15",
        "生效日、采购、头程、关税、WFS、仓储分摊（每件美元）、佣金百分数（15 表示 15%）。",
    ),
    "orders": (
        "订单行",
        "po,line,sku,day,units,sales,status",
        "po,line",
        "EXAMPLE-PO-001,1,EXAMPLE-LAMP-001,2026-01-05,3,120.00,Delivered",
        "采购订单号、行号、SKU、下单日、有效件数、不含税商品行总额、状态。整行取消填 Cancelled。",
    ),
    "refunds": (
        "退款与损失",
        "event,day,sku,amount,reason",
        "event",
        "EXAMPLE-R-001,2026-01-05,EXAMPLE-LAMP-001,5.00,Damaged",
        "事件号、发生日、SKU、净损失（正数扣款、负数冲回）、原因。不要重复扣除订单已扣的费用。",
    ),
    "ads": (
        "广告日明细",
        "day,sku,campaign,term,clicks,spend,attributed",
        "day,sku,campaign,term",
        "2026-01-05,EXAMPLE-LAMP-001,EXAMPLE-SP-001,desk lamp,24,6.00,80.00",
        "日期、推广 SKU、活动 ID、关键词或分组、点击、花费、归因销售额。只导入同一粒度，确认完整日期后才计算广告后利润。",
    ),
    "payouts": (
        "结算核对",
        "day,sku,net",
        "day,sku",
        "2026-01-05,EXAMPLE-LAMP-001,74.00",
        "按销售归属日及 SKU 汇总的净回款（含平台各费及退款，不含广告、货品成本与税）。不能直接使用打款日总额。",
    ),
    "rivals": (
        "竞品观察",
        "day,sku,rival,price",
        "day,sku,rival",
        "2026-01-05,EXAMPLE-LAMP-001,EXAMPLE-COMP-001,39.50",
        "记录日、自有 SKU、对标商品标识、含运费美元价。请使用有权使用的数据。",
    ),
}
STATUSES = {
    "created": "Created",
    "acknowledged": "Acknowledged",
    "shipped": "Shipped",
    "delivered": "Delivered",
    "cancelled": "Cancelled",
    "canceled": "Cancelled",
}
MONEY = set(
    [
        "price",
        "purchase",
        "freight",
        "duty",
        "wfs",
        "storage",
        "sales",
        "amount",
        "spend",
        "attributed",
        "net",
        "fee",
    ]
)


def iso(value, future=False):
    try:
        d = date.fromisoformat(value)
    except (ValueError, TypeError):
        raise Invalid("日期应为 YYYY-MM-DD") from None
    if d.isoformat() != value or d.year < 2000 or (not future and d > today()):
        raise Invalid("日期格式错误或超出范围，请使用美国中部日期")
    return value


def cents(value, signed=False):
    s = str(value)
    if not re.fullmatch(r"-?\d{1,9}(?:\.\d{1,2})?", s) or (not signed and s.startswith("-")):
        raise Invalid("金额或比例必须是最多两位小数的有效数字")
    return int(Decimal(s) * 100)


def clean(value, limit=160):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or any(ord(c) < 32 for c in value)
    ):
        raise Invalid(f"文本必填且不超过 {limit} 个字符，不可含换行或控制符")
    return value.strip()


def convert(k, v):
    if k in {"parent", "parent_title"} and not v:
        return ""
    if k == "eta" and not v:
        return None
    if k in MONEY:
        num = cents(v, k in ("net", "amount"))
        if k == "fee" and num > 10000:
            raise Invalid("佣金比例应在 0–100 之间")
        return num
    if k in ("stock", "units", "inbound", "clicks"):
        if not re.fullmatch(r"[0-9]{1,8}", v) or (k == "units" and int(v) < 1):
            raise Invalid("数量应为整数，订单行件数至少为 1")
        return int(v)
    if k in ("day", "asof", "effective", "eta"):
        return iso(v, k in ("effective", "eta"))
    if k == "status":
        if v.lower() not in STATUSES:
            raise Invalid("状态允许 Created / Acknowledged / Shipped / Delivered / Cancelled")
        return STATUSES[v.lower()]
    return clean(v, 500 if k == "title" else 100 if k == "sku" else 160)


def parse(kind, content):
    if kind not in SPECS:
        raise Invalid("未知报表类型")
    _, fields, keys, *_ = SPECS[kind]
    data = []
    seen = set()
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff"), newline=""), strict=True)
    if not reader.fieldnames or sorted(reader.fieldnames) != sorted(fields.split(",")):
        raise Invalid("表头不匹配，请下载模板。不要上传姓名、电话或地址等个人信息。")
    for row in reader:
        if len(data) >= 50000:
            raise Invalid("单次最多 5 万行，请按日期拆分")
        try:
            if None in row or None in row.values():
                raise Invalid("列数与表头不同")
            item = {}
            for k, v in row.items():
                try:
                    item[k] = convert(k, v.strip())
                except Invalid as e:
                    raise Invalid(f"{k} · {e}") from None
            key = tuple(item[x] for x in keys.split(","))
            if key in seen:
                raise Invalid(f"文件内 {keys} 重复，请先汇总")
            if kind == "stock" and bool(item["inbound"]) != bool(item["eta"]):
                raise Invalid("有在途时必须填写 ETA，无在途时请清空 ETA")
            seen.add(key)
            data.append(item)
        except Invalid as e:
            raise Invalid(f"第 {reader.line_num} 行 · {e}") from None
    if not data:
        raise Invalid("文件中没有数据行")
    return data


def apply(db, store, kind, data):
    """Use only columns and identifiers from the static specs above."""
    _, fields, keys, *_ = SPECS[kind]
    table = "products" if kind == "stock" else kind
    cols = fields.split(",")
    existing = {
        r[0]: r[1] for r in db.execute("SELECT sku,asof FROM products WHERE store=?", (store,))
    }
    if kind != "products":
        for item in data:
            if item["sku"] not in existing:
                raise Invalid(f"请先导入商品目录，缺少 SKU {item['sku']}")
            if kind == "stock" and (existing[item["sku"]] or "") > item["asof"]:
                raise Invalid(f"{item['sku']} 的库存快照比现有记录旧")
    if kind == "variants":
        titles = {}
        for r in data:
            key, title = r["parent"], r["parent_title"]
            if title and not key:
                raise Invalid("填写父体名称时也需填写父体编号")
            if key and title and titles.setdefault(key, title) != title:
                raise Invalid(f"父体 {key} 在文件中有多个不同名称")
        for parent, title in titles.items():
            db.execute(
                "UPDATE variants SET parent_title=? WHERE store=? AND parent=?",
                (title, store, parent),
            )
        for r in data:
            db.execute(
                """INSERT INTO variants(store,sku,parent,parent_title,source)
               VALUES(?,?,?,?,'manual') ON CONFLICT(store,sku) DO UPDATE SET
               parent=excluded.parent,parent_title=excluded.parent_title,source='manual'""",
                (store, r["sku"], r["parent"], titles.get(r["parent"], "")),
            )
        return
    if kind == "stock":
        sql = "UPDATE products SET stock=?, inbound=?, eta=?, asof=? WHERE store=? AND sku=?"
        db.executemany(
            sql,
            [(r["stock"], r["inbound"], r["eta"], r["asof"], store, r["sku"]) for r in data],
        )
    else:
        updates = ",".join(f"{k}=excluded.{k}" for k in cols if k not in keys.split(","))
        sql = (
            f"INSERT INTO {table}(store,{fields}) VALUES(?{',?' * len(cols)}) "
            f"ON CONFLICT(store,{keys}) DO UPDATE SET {updates}"
        )
        db.executemany(sql, [(store, *(item[k] for k in cols)) for item in data])

    if kind == "products":
        for r in data:
            if r.get("parent"):
                db.execute(
                    """INSERT INTO variants(store,sku,parent,parent_title,source)
                    VALUES(?,?,?,'','api') ON CONFLICT(store,sku) DO UPDATE SET parent=excluded.parent
                    WHERE variants.source='api'""",
                    (store, r["sku"], r["parent"]),
                )
