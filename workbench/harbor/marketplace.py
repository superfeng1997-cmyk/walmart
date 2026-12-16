"""US Marketplace, seller credentials only. OAuth exchange + allowlisted GETs.
Do not retain or log tokens, full responses, contacts or delivery addresses.
"""

import time as clock
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl
from uuid import uuid4

import httpx

from .connections import Seller, credential, seller
from .db import CT, today
from .imports import STATUSES, Invalid, cents, clean


def ready(store):
    return seller(store) is not None


def price(amount):
    try:
        val = Decimal(str(amount))
        if not val.is_finite() or not 0 <= val < 10**9 or val.as_tuple().exponent < -8:
            raise Invalid("金额超出可解析范围")
        if val != val.quantize(Decimal(".01")):
            raise Invalid("金额精度超过美分")
        return cents(format(val, ".2f"))
    except InvalidOperation:
        raise Invalid("接口未返回有效金额") from None


def unit_count(raw):
    number = str(raw)
    if not number.isascii() or not number.isdigit() or len(number) > 8:
        raise Invalid("订单数量必须为整数")
    return int(number)


def order_rows(order, *, quantities_only=False):
    # Walmart orderDate is epoch milliseconds or ISO-8601. PRODUCT charges
    # are line totals. Tax, shipping, cancelled lines and buyer details are excluded.
    raw = order["orderDate"]
    if str(raw).isdigit():
        at = datetime.fromtimestamp(int(raw) / 1000, UTC)
    else:
        at = datetime.fromisoformat(raw)
    if not at.tzinfo or at.year < 2000:
        raise Invalid("无法确定订单的下单时区或日期")
    for line in order["orderLines"]["orderLine"]:
        qty = unit_count(line["orderLineQuantity"]["amount"])
        statuses = {x["status"].lower() for x in line["orderLineStatuses"]["orderLineStatus"]}
        if quantities_only:
            if not statuses or qty < 1 or qty > 99999999:
                raise Invalid("订单状态或数量无效")
            if len(statuses) == 1:
                valid = 0 if STATUSES[next(iter(statuses))] == "Cancelled" else qty
            else:
                parts = [
                    (STATUSES[x["status"].lower()], unit_count(x["statusQuantity"]["amount"]))
                    for x in line["orderLineStatuses"]["orderLineStatus"]
                ]
                if any(n < 0 for _, n in parts) or sum(n for _, n in parts) != qty:
                    raise Invalid("部分取消的数量与订单件数不一致")
                valid = sum(n for status, n in parts if status != "Cancelled")
            yield dict(
                po=clean(str(order["purchaseOrderId"])),
                line=clean(str(line["lineNumber"])),
                sku=clean(line["item"]["sku"], 100),
                day=at.astimezone(CT).date().isoformat(),
                units=valid,
            )
            continue
        if len(statuses) != 1 or qty < 1 or qty > 99999999:
            raise Invalid("发现混合状态或部分取消的订单行，请先用 CSV 拆分并核对")
        status = STATUSES[statuses.pop()]
        charges = [
            c["chargeAmount"] for c in line["charges"]["charge"] if c["chargeType"] == "PRODUCT"
        ]
        if not charges or any(c["currency"] != "USD" for c in charges):
            raise Invalid("订单缺少 USD 商品行金额")
        yield dict(
            po=clean(str(order["purchaseOrderId"])),
            line=clean(str(line["lineNumber"])),
            sku=clean(line["item"]["sku"], 100),
            day=at.astimezone(CT).date().isoformat(),
            units=qty,
            sales=sum(price(c["amount"]) for c in charges),
            status=status,
        )


def item_row(item):
    a = item.get("price")
    if not isinstance(a, dict) or a.get("currency") != "USD":
        raise Invalid("存在未提供 USD 价格的商品，请用商品目录模板核对")
    parent = item.get("variantGroupId") or item.get("variantGroupID")
    return dict(
        parent=clean(str(parent)) if isinstance(parent, (str, int)) and parent else "",
        sku=clean(item["sku"], 100),
        title=clean(item["productName"], 500),
        price=price(a["amount"]),
        listing=clean(item.get("publishedStatus") or "UNKNOWN"),
    )


def stock_rows(payload):
    # Never infer WFS available-to-sell from on-hand, reserved or seller inventory.
    entries = payload.get("inventory") if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        raise Invalid("无法识别 WFS 库存响应，请用库存模板并核实接口权限")
    for r in entries:
        value = r.get("availableToSellQty")
        if value is None:
            value = r.get("availableToSellUnits")
        if not str(value).isdigit() or int(value) > 99999999:
            raise Invalid("缺少可辨识的 WFS 可售件数，请核对接口响应")
        yield dict(sku=clean(r["sku"], 100), stock=int(value), asof=today().isoformat())


class Marketplace:
    paths = {
        "products": "/v3/items",
        "orders": "/v3/orders",
        "stock": "/v3/wfs/inventory",
    }

    def __init__(self, store, transport=None):
        self.store = store
        self.transport = transport

    @staticmethod
    def headers():
        return {
            "WM_QOS.CORRELATION_ID": str(uuid4()),
            "WM_SVC.NAME": "Walmart Marketplace",
            "WM_MARKET": "us",
            "Accept": "application/json",
        }

    def client(self):
        return httpx.Client(
            base_url="https://marketplace.walmartapis.com",
            timeout=25,
            follow_redirects=False,
            trust_env=False,
            transport=self.transport,
        )

    def authorize(self, client, account: Seller):
        cid = credential(account.client_id)
        if ":" in cid:
            raise Invalid("Client ID 格式不正确")
        r = client.post(
            "/v3/token",
            data={"grant_type": "client_credentials"},
            auth=(cid, credential(account.secret)),
            headers=self.headers(),
        )
        if r.status_code != 200:
            raise Invalid(
                f"Marketplace 授权返回 HTTP {r.status_code}，请核对美国站卖家凭据或稍后再试。"
            )
        try:
            token = r.json()["access_token"]
        except (ValueError, KeyError, TypeError):
            token = None
        if (
            not isinstance(token, str)
            or not token.strip()
            or not token.isascii()
            or not token.isprintable()
        ):
            raise Invalid("未能获取 Marketplace 访问令牌，请核对授权。")
        return token

    def test(self, account: Seller):
        # A successful exchange establishes authentication, not API read scopes.
        try:
            with self.client() as client:
                self.authorize(client, account)
        except httpx.HTTPError:
            raise Invalid("无法连接 Walmart 授权服务，请检查网络后重试。") from None

    def request(self, client, kind, params, token):
        h = self.headers()
        h["WM_SEC.ACCESS_TOKEN"] = token
        for attempt in range(3):
            r = client.get(self.paths[kind], params=params, headers=h)
            if r.status_code not in (429, 502, 503, 504) or attempt == 2:
                break
            wait = r.headers.get("Retry-After", str(2**attempt))
            if not wait.isdigit() or int(wait) > 8:
                break
            clock.sleep(int(wait))
        if r.status_code != 200:
            raise Invalid(
                f"Marketplace 读取返回 HTTP {r.status_code}，请核对权限、网络或限流。没有写入数据。"
            )
        return r.json()

    def fetch(self, kind, days, *, through=None, quantities_only=False):
        account = seller(self.store)
        if kind not in self.paths or not account:
            raise Invalid("请在运行电脑上配置当前店铺的 Marketplace 卖家凭据")
        start = (through or today()) - timedelta(days=days - 1)
        ts = datetime.combine(start, time.min, CT).astimezone(UTC)
        params = {
            "products": {"limit": 50, "nextCursor": "*"},
            "orders": {
                "limit": 100,
                "createdStartDate": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
            "stock": {"limit": 100, "offset": 0},
        }[kind]
        if kind == "orders":
            params["shipNodeType"] = "WFSFulfilled"
            if through:
                until = datetime.combine(through + timedelta(days=1), time.min, CT).astimezone(UTC)
                params["createdEndDate"] = (
                    (until - timedelta(milliseconds=1))
                    .isoformat(timespec="milliseconds")
                    .replace("+00:00", "Z")
                )
        data = []
        seen = set()
        try:
            with self.client() as client:
                token = self.authorize(client, account)
                for _ in range(300):
                    page = self.request(client, kind, params, token)
                    if kind == "products":
                        items = page["ItemResponse"]
                        data.extend(item_row(i) for i in items)
                        nxt = page.get("nextCursor")
                        params["nextCursor"] = nxt
                    elif kind == "orders":
                        body = page["list"]
                        for entry in body["elements"]["order"]:
                            lines = list(order_rows(entry, quantities_only=quantities_only))
                            if not lines:
                                raise Invalid("订单缺少商品行，已停止以免漏计")
                            data.extend(lines)
                        nxt = body["meta"].get("nextCursor")
                        if nxt:
                            # A cursor can only change the query, never the destination host.
                            params = (
                                dict(parse_qsl(nxt.lstrip("?")))
                                if nxt.startswith("?")
                                else {"nextCursor": nxt}
                            )
                            if not params:
                                raise Invalid("无法解析订单分页标识")
                    else:
                        batch = list(stock_rows(page["payload"]))
                        data.extend(batch)
                        params["offset"] += len(batch)
                        nxt = params["offset"] if len(batch) >= params["limit"] else None
                    if not nxt:
                        break
                    if nxt in seen:
                        raise Invalid("接口重复返回分页标识，已停止导入")
                    seen.add(nxt)
                else:
                    raise Invalid("超过单次同步页数，请缩短查询周期")
        except Invalid:
            raise
        except httpx.HTTPError:
            raise Invalid("Marketplace 网络或 TLS 连接失败，请稍后重试") from None
        except (
            KeyError,
            ValueError,
            TypeError,
            OverflowError,
            AttributeError,
            OSError,
        ):
            raise Invalid(
                "无法识别 Marketplace 响应，请检查接口版本和账号权限，改用 CSV 导入"
            ) from None
        keys = {(r.get("po"), r.get("line")) if kind == "orders" else r["sku"] for r in data}
        if len(keys) != len(data):
            raise Invalid("发现重复行，请核对分页或仓库维度，未导入")
        if not data and not quantities_only:
            raise Invalid("该范围内没有可导入的数据")
        return data
