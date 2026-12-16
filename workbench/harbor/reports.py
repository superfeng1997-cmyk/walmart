"""Field-driven report import. Filenames never determine the financial meaning of rows."""

import csv
import io
import re
import unicodedata
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .imports import SPECS, Invalid, clean, convert, iso, parse
from .sheets import MAX_ROWS, read_sheet

AD_REPORTS = {
    "adItem": [
        "Item Performance",
        "商品",
        "文件名前缀 ItemPerformance_。优先导入，可提供 Item Id 和 SKU Id 对照。",
    ],
    "itemKeyword": [
        "Item Keyword Performance",
        "商品关键词",
        "文件名前缀 ItemKeywordPerformance_。区分搜索词和投放词，不与商品表相加。",
    ],
    "campaign": ["Campaign Performance", "广告活动", "活动汇总只做独立分析。"],
    "adGroup": ["Ad Group Performance", "广告组", "保留 Ad Group ID 或名称。仅独立分析。"],
    "keyword": ["Keyword Performance", "关键词", "保留关键词或关键词 ID。仅独立分析。"],
}

# Names in the US seller catalog and the separate Sponsored Search reporting program.
# The labels here are also rendered by the standalone demo.
SOURCES = {
    "products": [
        "Seller Center",
        "Item Report",
        "ITEM",
        "原表可导入",
        "商品目录和 Item ID。商品 API 也可导入目录。",
    ],
    "variants": [
        "Seller Center",
        "Item Report",
        "ITEM",
        "可选整理",
        "有 Variant Group ID 时随商品目录导入。自定义父体用对照模板。",
    ],
    "stock": [
        "Seller Center · WFS",
        "WFS Inventory Health Report",
        "",
        "需整理",
        "取可售库存，补充在途件数和预计可售日。API 可单独读取可售数。",
    ],
    "orders": [
        "Seller Center · WFS",
        "WFS Orders Report",
        "WFS_ORDERS",
        "需整理",
        "可用订单 API。手工补历史时只保留采购单号、行号等模板字段，移除所有买家资料。",
    ],
    "refunds": [
        "Seller Center · WFS",
        "WFS Customer Returns Report",
        "WFS_CUSTOMER_RETURNS",
        "需整理",
        "结合 Recon Report 核对退损及冲回。退货数量不能直接当作净损失。",
    ],
    "ads": [
        "Walmart Connect · Ad Center",
        "Item Performance",
        "adItem",
        "原表可导入",
        "支持 Item Performance 和 Item Keyword Performance。可选全部时间、自定义日期或按天明细。",
    ],
    "payouts": [
        "Seller Center · Payments",
        "Recon Report",
        "Reconciliation Report",
        "需整理",
        "按销售日和 SKU 归集净回款。WFS Settlement Report（SETTLEMENT）可辅助核对，避免重复扣费。",
    ],
    "costs": [
        "自有资料",
        "采购与物流成本台账",
        "",
        "自行填写",
        "采购、头程与关税来自自有台账。WFS Settlement Report 可辅助核对履约费。",
    ],
    "rivals": [
        "自有资料",
        "竞品观察记录",
        "",
        "自行填写",
        "对标商品与到手价需另行维护。Buy Box Report（BUYBOX）仅作参考。",
    ],
}
SHARED = {
    "sku": [
        "sku",
        "seller sku",
        "seller sku id",
        "item sku",
        "advertised sku",
        "advertised item sku",
        "advertised seller sku",
        "advertised product sku",
        "advertiser sku",
        "merchant sku",
        "offer sku",
        "sku id",
        "partner sku",
    ],
    "item": [
        "item id",
        "walmart item id",
        "advertised item id",
        "advertised walmart item id",
        "ad item id",
        "item number",
        "us item id",
        "walmart.com item id",
        "advertised item number",
    ],
}
PRODUCTS = {
    **SHARED,
    "title": ["product name", "item name", "product title", "item title", "title", "name"],
    "price": [
        "price",
        "selling price",
        "current price",
        "offer price",
        "price usd",
        "selling price usd",
        "current price usd",
        "item price",
    ],
    "listing": [
        "published status",
        "publishing status",
        "listing status",
        "publish status",
        "listing",
    ],
    "parent": ["variant group id", "variant group identifier", "variant group", "variantgroupid"],
}
ADS = {
    "day": [
        "date",
        "day",
        "report date",
        "reporting date",
        "activity date",
        "calendar date",
        "date utc",
        "date pst",
        "date cst",
        "date cdt",
    ],
    **SHARED,
    "campaign": ["campaign id", "campaign name", "campaign"],
    "group": ["ad group id", "ad group name", "ad group"],
    "term": [
        "bidded keyword",
        "keyword",
        "keyword text",
        "search keyword",
        "bid keyword",
        "keyword id",
        "targeting keyword",
    ],
    "clicks": [
        "clicks",
        "num ads clicked",
        "ad clicks",
        "number of clicks",
        "number of ads clicked",
        "total clicks",
        "click count",
    ],
    "spend": [
        "ad spend",
        "total ad spend",
        "ad spend usd",
        "total spend",
        "spend",
        "amount spent",
        "advertising spend",
        "cost",
        "total cost",
        "cost usd",
        "ad spend dollars",
    ],
    "attributed": [],
}
SALES = {
    "totalattributedsales",
    "totalattributedsalesrevenue",
    "totalattributedsale",
    "attributedsales",
    "attributedsalesrevenue",
    "totalattributedrevenue",
    "totalattributedsalesamount",
    "totalattributedordersales",
    "revenue",
    "totalattributedsalesincludingother",
    "totalattributedsalesincludingothers",
    "adsales",
    "totaladsales",
    "attributedrevenue",
    "attributed",
}
PII = re.compile(
    r"email|phonenumber|address|customername|buyername|shippingname|firstname|lastname|postalcode|privatekey|clientsecret|accesstoken|apikey"
)


def norm(s):
    return re.sub("[^a-z0-9]", "", unicodedata.normalize("NFKC", s).casefold())


def attribution(label):
    name = norm(label).replace("usd", "")
    windows = re.findall(r"(14|30|3|7|1|28)(?:days?|d)(?!i)", name)
    core = re.sub(r"(?:14|30|3|7|1|28)(?:days?|d)(?!i)", "", name)
    core = core.replace("attributionwindow", "").replace("attributionperiod", "")
    if core in SALES and len(windows) <= 1:
        return windows[0] + " 天" if windows else "报表默认"
    return None


def guess(fields, spec):
    names = [norm(s) for s in fields]
    mapping = {}
    for key, aliases in spec.items():
        if key == "attributed":
            options = [i for i, f in enumerate(fields) if attribution(f)]
            if len(options) == 1:
                mapping[key] = options[0]
        else:
            for alias in aliases:
                normalized = norm(alias)
                if normalized in names:
                    if names.count(normalized) == 1:
                        mapping[key] = names.index(normalized)
                    break
    return mapping


def header(sheet, kind):
    spec = ADS if kind == "ads" else PRODUCTS
    for index, (_, row) in enumerate(sheet[:20]):
        row = row.copy()
        while row and not row[-1]:
            row.pop()
        suggested = guess(row, spec)
        if len(suggested) < 2:
            continue
        if any(PII.search(norm(k)) for k in row):
            raise Invalid("检测到买家信息或凭据列，请移除敏感列后再导入。")
        if any(len(k) > 150 or any(ord(c) < 32 and c not in "\r\n" for c in k) for k in row):
            raise Invalid("请核对报表表头，列名过长或含不可识别的字符。")
        row = [" ".join(k.split()) for k in row]
        data = sheet[index + 1 :]
        if not 1 <= len(data) <= MAX_ROWS:
            raise Invalid("数据行应为 1 至 50,000 行，请检查报表或按日期拆分。")
        if any(any(values[len(row) :]) for _, values in data):
            raise Invalid("报表行的列数超过表头。请检查逗号、引号和表头。")
        return row, data, suggested
    raise Invalid("未找到可识别的表头。请检查所选报表，或使用本页的标准模板。")


def standard(kind, sheet):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerows(values for _, values in sheet)
    return parse(kind, stream.getvalue())


def money(value):
    s = value.strip().replace("\u00a0", " ").strip()
    s = re.sub(r"^(?:US\$|USD|\$)\s*|\s*USD$", "", s, flags=re.I)
    if not re.fullmatch(r"(?:[0-9]{1,9}|[0-9]{1,3}(?:,[0-9]{3}){1,2})(?:\.[0-9]{1,12})?", s):
        raise Invalid("金额应为非负美元数值。空值、横线及其他币种请先核对。")
    try:
        return Decimal(s.replace(",", "")) * 100
    except InvalidOperation:
        raise Invalid("金额格式无法识别。") from None


def integer(value):
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.0+)?", value):
        raise Invalid("点击数应为非负整数。")
    return convert("clicks", value.split(".")[0].replace(",", ""))


def day(value):
    for fmt in (
        "%Y-%m-%d",
        "%m/%d/%Y",
        "%Y/%m/%d",
        "%m-%d-%Y",
        "%b %d, %Y",
        "%B %d, %Y",
        "%Y%m%d",
        "%m/%d/%y",
        "%d-%b-%Y",
    ):
        try:
            parsed = datetime.strptime(value, fmt)
        except ValueError:
            continue
        return iso(parsed.date().isoformat())
    raise Invalid("日期无法识别。请选择 Daily 日报，保留 Date 列，不要使用跨日合计。")


def item_id(value):
    if not value:
        return ""
    s = re.sub(r"\.0+$", "", value)
    if not re.fullmatch(r"[0-9]{1,30}", s):
        raise Invalid("Item ID 应为数字，请保留原始精度。不要选择 WPID、UPC 或商品名。")
    return s


def rows(data, columns, fields):
    currency = [
        i for i, k in enumerate(fields) if norm(k) in ("currency", "currencycode", "currencytype")
    ]
    for n, line in data:
        if any(
            i < len(line) and line[i].upper() not in {"", "USD", "US$", "$", "US DOLLAR"}
            for i in currency
        ):
            raise Invalid(f"第 {n} 行 · 仅支持美国站 USD。")
        yield n, {k: line[i] if i < len(line) else "" for k, i in columns.items()}


def catalog(record, links_only):
    sku = clean(record.get("sku", ""), 100)
    item = item_id(record.get("item", ""))
    if links_only:
        if not item:
            raise Invalid("此模式每行都需要 Item ID。")
        return {"sku": sku, "item": item}
    result = dict(
        sku=sku,
        title=clean(record.get("title", ""), 500),
        price=int(money(record.get("price", "")).to_integral_value(rounding=ROUND_HALF_UP)),
        listing=clean(record.get("listing", "")),
    )
    if item:
        result["item"] = item
    if record.get("parent"):
        result["parent"] = clean(record["parent"])
    return result


def ads_row(record, links, analysis=False):
    item = item_id(record.get("item", ""))
    sku = record.get("sku") or links.get(item, "")
    when = day(record["day"])
    campaign = clean(record["campaign"])
    group = record.get("group") or ""
    term = record.get("term") or ""
    if analysis and "term" in record and not term:
        raise Invalid("缺少关键词，请核对报表类型。")
    if analysis and "group" in record and not group:
        raise Invalid("缺少广告组，请核对报表类型。")
    if not term:
        term = ("广告组汇总" if group else "活动汇总") if analysis else "商品投放"
    if group:
        term = group + " · " + term
    term = clean(term)
    spend = money(record["spend"])
    attributed = money(record["attributed"])
    clicks = integer(record["clicks"])
    if not analysis and not sku and not item:
        raise Invalid("缺少推广商品 SKU 和 Item ID。无法分摊活动级数据。")
    if sku:
        sku = clean(sku, 100)
    return dict(
        day=when,
        sku=sku,
        item=item,
        campaign=campaign,
        term=term,
        clicks=clicks,
        spend=spend,
        attributed=attributed,
    )


def prepare(db, sid, batch):
    """Return (rows, metadata, mapping dialog). User decisions never write outside commit."""
    kind = batch.kind
    if kind not in ("ads", "products"):
        raise Invalid("其他报表请按本页模板整理为 CSV。")
    sheet = read_sheet(batch.content)
    standard_fields = SPECS[kind][1].split(",")
    if sorted(sheet[0][1]) == sorted(standard_fields):
        if batch.analysis or batch.links_only:
            raise Invalid("标准模板无需另行指定原表用途。")
        return standard(kind, sheet), None, None
    fields, data, suggested = header(sheet, kind)
    spec = ADS if kind == "ads" else PRODUCTS
    known = [norm(s) for s in fields]
    if kind == "ads" and any(
        k in known
        for k in (
            "purchaseditemid",
            "purchasedsku",
            "purchaseditemname",
            "attributeditemid",
            "purchaseditemsku",
        )
    ):
        raise Invalid(
            "该文件包含被购买商品，可能是 Attributed Purchases。请使用推广商品的 Item Performance 日报。"
        )
    columns = batch.mapping if batch.mapping is not None else suggested
    if (
        not set(columns) <= set(spec)
        or len(columns) != len(set(columns.values()))
        or any(not 0 <= i < len(fields) or not fields[i] for i in columns.values())
    ):
        raise Invalid("请选择有效且互不重复的报表列。")
    view = dict(
        kind=kind,
        fields=fields,
        mapping=columns,
        count=len(data),
        sales=[i for i, s in enumerate(fields) if attribution(s)] if kind == "ads" else [],
        links_only=batch.links_only,
        analysis=batch.analysis
        if batch.mapping is not None
        else (kind == "ads" and not {"sku", "item"} & set(columns)),
        unmapped=[],
        period=kind == "ads" and "day" not in suggested,
    )
    if batch.mapping is None:
        if (
            kind == "products"
            and "item" in columns
            and not {"title", "price", "listing"} <= set(columns)
        ):
            view["links_only"] = True
        return [], None, view
    if kind == "ads":
        if batch.links_only or not {"campaign", "clicks", "spend", "attributed"} <= set(columns):
            raise Invalid("请指定活动、点击、花费与总归因销售额。")
        period = "day" not in columns
        if period and "day" in suggested:
            raise Invalid("原表中有日期，请选择 Date 列按天导入。")
        if not period and (
            batch.period_start
            or batch.period_end
            or batch.dates_unknown
            or batch.all_time
            or batch.attribution_days
        ):
            raise Invalid("日报应使用文件中的日期和归因列，请核对所选报表。")
        if not period and batch.analysis and ({"item", "sku"} & set(columns) or batch.items):
            raise Invalid("独立汇总不使用 SKU 或 Item ID。若为商品日报，请改选计入商品利润。")
        if not period and not batch.analysis and not {"item", "sku"} & set(columns):
            raise Invalid(
                "当前文件缺少 SKU 或 Item ID。Campaign Performance 等汇总无法分摊到商品，请下载 Item Performance。"
            )
        if "term" in suggested and "term" not in columns:
            raise Invalid("检测到关键词维度，请选择对应关键词列，或改用 Item Performance。")
        if any(k in known for k in ("advertiserid", "accountid")):
            index = next(i for i, k in enumerate(known) if k in ("advertiserid", "accountid"))
            if len({row[index] for _, row in data if len(row) > index and row[index]}) > 1:
                raise Invalid("同一文件中检测到多个广告主，请按广告主拆分后再导入。")
        sale_col = fields[columns["attributed"]]
        if view["sales"] and columns["attributed"] not in view["sales"]:
            raise Invalid("请选择识别到的总归因销售额列。")
        if re.search(
            "direct|other|indirect|clicks|units|orders|roas|acos|spend|conversion", norm(sale_col)
        ):
            raise Invalid("请选择总归因销售额，不要选择直接、其他归因、订单数或比率。")
        window = attribution(sale_col) or "手动指定"
        if period:
            from .ad_periods import build

            return build(db, sid, batch, fields, data, columns, window)
        report = "itemKeyword" if "term" in columns else "adItem"
        if batch.analysis:
            report = (
                "keyword" if "term" in columns else "adGroup" if "group" in columns else "campaign"
            )
        title = AD_REPORTS[report][0]
    else:
        if batch.analysis:
            raise Invalid("仅广告报表支持独立分析。")
        required = {"sku", "item"} if batch.links_only else {"sku", "title", "price", "listing"}
        if not required <= set(columns):
            raise Invalid("请指定 SKU、商品名、价格和发布状态。已有商品可改为只更新 Item ID 对照。")
        report = "links" if batch.links_only else "catalog"
        title = "Item Report" + (" · 仅匹配 Item ID" if batch.links_only else "")
        window = ""
    existing = dict(db.execute("SELECT item,sku FROM item_links WHERE store=?", (sid,)))
    allowed = {r[0] for r in db.execute("SELECT sku FROM products WHERE store=?", (sid,))}
    if kind == "ads" and not batch.analysis and not allowed:
        raise Invalid("请先导入对应店铺的 Item Report 商品目录。")
    links = existing.copy()
    for item, sku in batch.items.items():
        if (
            kind != "ads"
            or not item_id(item)
            or sku not in allowed
            or (item in existing and existing[item] != sku)
        ):
            raise Invalid("请选择当前店铺中尚未绑定该 Item ID 的正确 SKU。")
        links[item] = sku
    missing = set()
    grouped = {}
    duplicates = set()
    assigned = {}
    for line, record in rows(data, columns, fields):
        try:
            if kind == "ads":
                r = ads_row(record, links, batch.analysis)
            else:
                r = catalog(record, batch.links_only)
            item, sku = r.get("item"), r["sku"]
            if item and sku:
                if links.setdefault(item, sku) != sku:
                    raise Invalid(f"Item ID {item} 已对应其他 SKU，请核对店铺和商品目录。")
                assigned[item] = sku
            if not sku and not batch.analysis:
                missing.add(item)
                continue
            if (kind == "ads" or batch.links_only) and not batch.analysis and sku not in allowed:
                raise Invalid(f"店内未找到 SKU {sku}，请先导入本店商品目录或核对匹配列。")
            if kind == "products":
                if sku in grouped:
                    raise Invalid("SKU 重复，请先整理为每个 SKU 一行。")
                grouped[sku] = r
                continue
            key = (r["day"], sku, r["campaign"], r["term"])
            values = tuple(record.values())
            if values in duplicates:
                raise Invalid("同一文件出现完全重复的广告明细，请先核对重复行。")
            duplicates.add(values)
            if key in grouped:
                prev = grouped[key]
                for metric in ["spend", "attributed", "clicks"]:
                    prev[metric] += r[metric]
            else:
                grouped[key] = r
        except Invalid as e:
            raise Invalid(f"第 {line} 行 · {e}") from None
    if missing:
        view["unmapped"] = sorted(missing)[:30]
        view["unmapped_count"] = len(missing)
        return [], None, view
    if not grouped:
        raise Invalid("报表中没有可导入的商品数据。")
    result = list(grouped.values())
    meta = dict(
        title=title,
        report=report,
        window=window,
        raw=len(data),
        new_items=len(set(assigned) - set(existing)),
        links=assigned,
    )
    if kind == "ads":
        for r in result:
            r.pop("item", None)
            if batch.analysis:
                r.pop("sku", None)
            for field in ("spend", "attributed"):
                r[field] = int(r[field].to_integral_value(rounding=ROUND_HALF_UP))
                if r[field] > 99_999_999_999:
                    raise Invalid("同一分组金额超出限制，请检查分组和单位。")
        dates = {r["day"] for r in result}
        meta.update(
            start=min(dates),
            end=max(dates),
            days=len(dates),
            analysis=batch.analysis,
            keys_used="/".join(
                norm(fields[columns[k]]) if k in columns else ""
                for k in ("campaign", "group", "term")
            ),
            sku_count=0 if batch.analysis else len({r["sku"] for r in result}),
            sales_column=sale_col,
            **{k: sum(r[k] for r in result) for k in ("clicks", "spend", "attributed")},
        )
    return result, meta, None


def guard_ads(db, sid, data, meta):
    """Keep incompatible daily aggregations and attribution windows out of the ledger."""
    dates = {r["day"] for r in data}
    pair = (meta["report"], meta["window"], meta["keys_used"]) if meta else ("template", "", "")
    independent = meta and meta["analysis"]
    scope = "|".join(pair[:2]) if independent else "ledger"
    formats = {
        r[0]: (r[1], r[2], r[3])
        for r in db.execute(
            """SELECT day,report,attribution,keys_used FROM ad_formats
            WHERE store=? AND day BETWEEN ? AND ? AND scope=?""",
            (sid, min(dates), max(dates), scope),
        )
    }
    if meta and not independent:
        for row in db.execute(
            "SELECT DISTINCT day FROM ads WHERE store=? AND day BETWEEN ? AND ?",
            (sid, min(dates), max(dates)),
        ):
            formats.setdefault(row[0], ("template", "", ""))
    for d in sorted(dates):
        if d in formats and formats[d] != pair:
            raise Invalid(
                f"{d} 已有不同报表类型、归因窗口或分组列的广告数据。请沿用原报表和活动、广告组、关键词列，避免重复计算。"
            )
    if meta:
        db.executemany(
            "INSERT OR IGNORE INTO ad_formats VALUES(?,?,?,?,?,?)",
            [(sid, d, scope, *pair) for d in dates],
        )
    if independent:
        return
    confirmed = {
        r[0]
        for r in db.execute(
            "SELECT day FROM coverage WHERE store=? AND day BETWEEN ? AND ?",
            (sid, min(dates), max(dates)),
        )
    }
    reset = set()
    for row in data:
        d = row["day"]
        if d not in confirmed or d in reset:
            continue
        old = db.execute(
            """SELECT clicks,spend,attributed FROM ads
            WHERE store=? AND day=? AND sku=? AND campaign=? AND term=?""",
            (sid, d, row["sku"], row["campaign"], row["term"]),
        ).fetchone()
        if not old or tuple(old) != (row["clicks"], row["spend"], row["attributed"]):
            reset.add(d)
    if reset:
        db.executemany("DELETE FROM coverage WHERE store=? AND day=?", [(sid, d) for d in reset])
    if meta:
        meta["reset_coverage"] = len(reset)


def link_items(db, sid, links):
    for item, sku in links.items():
        row = db.execute(
            "SELECT sku FROM item_links WHERE store=? AND item=?", (sid, item)
        ).fetchone()
        if row and row[0] != sku:
            raise Invalid(f"Item ID {item} 已绑定其他 SKU，请先核对商品。")
    db.executemany(
        "INSERT OR IGNORE INTO item_links VALUES(?,?,?)",
        [(sid, item, sku) for item, sku in links.items()],
    )


def save_breakdown(db, sid, data, meta):
    # Independent daily aggregates must never flow into the SKU spend or coverage tables.
    db.executemany(
        """INSERT INTO ad_breakdowns
        (store,day,report,attribution,campaign,term,clicks,spend,attributed)
        VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(store,day,report,attribution,campaign,term)
        DO UPDATE SET clicks=excluded.clicks,spend=excluded.spend,attributed=excluded.attributed""",
        [
            (
                sid,
                r["day"],
                meta["report"],
                meta["window"],
                r["campaign"],
                r["term"],
                r["clicks"],
                r["spend"],
                r["attributed"],
            )
            for r in data
        ],
    )


def views(db, sid, start, end):
    result = {}
    query = """SELECT report,attribution,campaign,term,sum(clicks) clicks,sum(spend) spend,
        sum(attributed) attributed FROM ad_breakdowns WHERE store=? AND day BETWEEN ? AND ?
        GROUP BY report,attribution,campaign,term ORDER BY report,attribution,spend DESC"""
    for row in db.execute(query, (sid, start, end)):
        item = dict(row)
        report = item.pop("report")
        window = item.pop("attribution")
        group = result.setdefault(
            report + "|" + window, {"level": report, "window": window, "rows": []}
        )
        group["rows"].append(item)
    return result
