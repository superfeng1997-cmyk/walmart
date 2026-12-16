"""Walmart Connect exports without a Date column. Never post period totals into daily P&L."""

import hashlib
import json
import zlib
from decimal import ROUND_HALF_UP

from .db import stamp
from .imports import Invalid, clean, iso
from .reports import AD_REPORTS, guess, integer, item_id, money, rows

EXTRA = {
    "campaign_name": ["campaign name"],
    "group_name": ["ad group name"],
    "title": ["item name", "product name"],
    "search": ["searched keyword", "search term", "customer search term", "search query"],
    "match": ["match type", "keyword match type"],
    "impressions": ["impressions", "num ads shown", "total impressions"],
    "orders": ["orders", "total attributed orders"],
    "units": ["units sold", "total attributed units"],
    "cart": ["total add to cart"],
    "views": ["total product detail page views"],
}
COUNTS = ("clicks", "impressions", "orders", "units", "cart", "views")


def references(db, sid):
    # Only ad display labels. These references do not create or reassign seller catalog products.
    refs = dict(db.execute("SELECT item,sku FROM ad_references WHERE store=?", (sid,)))
    refs.update(db.execute("SELECT item,sku FROM item_links WHERE store=?", (sid,)))
    return refs


def period_key(batch, report, window):
    if batch.all_time:
        if batch.dates_unknown or batch.period_start or batch.period_end:
            raise Invalid("全部时间不能同时指定其他日期。")
        start = end = ""
        scope = "all"
    elif batch.dates_unknown:
        if batch.period_start or batch.period_end:
            raise Invalid("日期待核实的报表应留空日期。")
        start = end = ""
        scope = "unknown-" + hashlib.sha256(batch.content.encode("ascii")).hexdigest()
    else:
        if not batch.period_start or not batch.period_end:
            raise Invalid("原表没有 Date 列。请填写下载时的起止日期，或选择日期待核实。")
        start, end = iso(batch.period_start), iso(batch.period_end)
        if start > end:
            raise Invalid("开始日期不能晚于结束日期。")
        scope = start + "/" + end
    if batch.attribution_days:
        selected = batch.attribution_days + " 天"
        if window.endswith(" 天") and window != selected:
            raise Invalid("所选归因窗口与原表的总归因销售额列不一致。")
        window = selected
    if window in ("报表默认", "手动指定"):
        window = "未注明"
    return start, end, window, "|".join([report, window, scope])


def build(db, sid, batch, fields, data, columns, window):
    if batch.items:
        raise Invalid("整段汇总独立保存，请使用原表中的商品标识。")
    extra = guess(fields, EXTRA)
    mapping = {**columns, **extra}
    product = bool({"sku", "item"} & columns.keys())
    keyword = "term" in columns or "search" in extra
    report = (
        ("itemKeyword" if keyword else "adItem")
        if product
        else ("keyword" if keyword else "adGroup" if "group" in columns else "campaign")
    )
    start, end, window, slot = period_key(batch, report, window)
    refs = references(db, sid)
    assigned = {}
    result = []
    seen = set()
    # Some valid rows share every visible grouping key. Keep each source row and its measures.
    for (line, r), (_, source) in zip(rows(data, mapping, fields), data, strict=True):
        try:
            key = tuple(source)
            if key in seen:
                raise Invalid("整行重复，请检查是否把相同的报表拼接了多次。")
            seen.add(key)
            item = item_id(r.get("item", ""))
            sku = clean(r["sku"], 100) if r.get("sku") else ""
            if product and not (item or sku):
                raise Invalid("缺少推广商品标识。")
            if item and sku:
                if assigned.setdefault(item, sku) != sku:
                    raise Invalid("同一个 Item Id 对应多个 SKU Id，请核对报表。")
                if item in refs and refs[item] != sku:
                    raise Invalid("本店已有不同的 Item Id 与 SKU 对照，请核对报表所属店铺。")
            record = {"item": item, "sku": sku, "campaign": clean(r["campaign"])}
            for k in ("group", "term", "search", "match", "title", "campaign_name", "group_name"):
                if r.get(k):
                    record[k] = clean(r[k], 500 if k == "title" else 200)
            for k in COUNTS:
                if k in r and r[k]:
                    record[k] = integer(r[k])
                elif k == "clicks":
                    raise Invalid("点击量不能为空。")
            for k in ("spend", "attributed"):
                record[k] = int(money(r[k]).to_integral_value(rounding=ROUND_HALF_UP))
            result.append(record)
        except Invalid as exc:
            raise Invalid(f"第 {line} 行 · {exc}") from None
    known = {**refs, **assigned}
    items = {r["item"] or r["sku"] for r in result} - {""}
    unresolved = {
        r["item"] for r in result if r["item"] and not r["sku"] and r["item"] not in known
    }
    totals = {
        k: sum(row[k] for row in result) if all(k in row for row in result) else None
        for k in (*COUNTS, "spend", "attributed")
    }
    prior = db.execute(
        "SELECT summary FROM ad_periods WHERE store=? AND slot=?", (sid, slot)
    ).fetchone()
    meta = dict(
        title=AD_REPORTS[report][0],
        period=True,
        analysis=True,
        report=report,
        window=window,
        start=start,
        end=end,
        all_time=batch.all_time,
        slot=slot,
        raw=len(result),
        links=assigned,
        new_items=len(assigned.keys() - refs.keys()),
        sku_count=len(items),
        unmatched=len(unresolved),
        search_count=len({r["search"] for r in result if r.get("search")}),
        sales_column=fields[columns["attributed"]],
        replaced=json.loads(prior[0])["raw"] if prior else 0,
        **totals,
    )
    return result, meta, None


def save(db, sid, data, meta):
    """One complete snapshot per shop, date interval, report type and attribution window."""
    summary = {
        k: v
        for k, v in meta.items()
        if k not in ("links", "slot", "replaced", "new_items", "unmatched")
    }
    payload = zlib.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(), 3)
    db.executemany(
        "INSERT OR IGNORE INTO ad_references VALUES(?,?,?)",
        [(sid, item, sku) for item, sku in meta["links"].items()],
    )
    db.execute(
        """INSERT INTO ad_periods(store,slot,saved,summary,payload) VALUES(?,?,?,?,?)
        ON CONFLICT(store,slot) DO UPDATE SET
        saved=excluded.saved,summary=excluded.summary,payload=excluded.payload""",
        (sid, meta["slot"], stamp(), json.dumps(summary, ensure_ascii=False), payload),
    )
    return db.execute(
        "SELECT id FROM ad_periods WHERE store=? AND slot=?", (sid, meta["slot"])
    ).fetchone()[0]


def summaries(db, sid):
    return [
        dict(id=r[0], saved=r[1], **json.loads(r[2]))
        for r in db.execute(
            "SELECT id,saved,summary FROM ad_periods WHERE store=? ORDER BY saved DESC,id DESC",
            (sid,),
        )
    ]


def read(db, sid, report_id):
    stored = db.execute(
        "SELECT summary,payload FROM ad_periods WHERE store=? AND id=?", (sid, report_id)
    ).fetchone()
    if not stored:
        raise Invalid("未找到本店的整段广告报表，请刷新。")
    data = json.loads(zlib.decompress(stored[1]))
    refs = references(db, sid)
    missing = set()
    for row in data:
        if not row["sku"] and row["item"]:
            row["sku"] = refs.get(row["item"], "")
            if not row["sku"]:
                missing.add(row["item"])
    return dict(id=report_id, rows=data, unmatched=len(missing), **json.loads(stored[0]))
