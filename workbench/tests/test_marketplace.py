import os
import secrets
import unittest
from unittest.mock import patch

import httpx

from harbor.imports import Invalid
from harbor.marketplace import Marketplace, order_rows, stock_rows


class ReadOnlyMarketplace(unittest.TestCase):
    def setUp(self):
        # Random, local test inputs used only with httpx.MockTransport.
        binding = patch.dict(
            os.environ, WM_1_CLIENT_ID=secrets.token_hex(), WM_1_CLIENT_SECRET=secrets.token_hex()
        )
        binding.start()
        self.addCleanup(binding.stop)
        self.requests = []

    def client(self, responses):
        access = secrets.token_hex()

        def mock(req):
            self.assertEqual(req.url.host, "marketplace.walmartapis.com")
            self.assertEqual(req.url.scheme, "https")
            self.requests.append(req)
            self.assertTrue(req.headers.get("wm_qos.correlation_id"))
            if req.url.path == "/v3/token":
                self.assertEqual(req.method, "POST")
                self.assertEqual(req.content, b"grant_type=client_credentials")
                self.assertTrue(req.headers["Authorization"].startswith("Basic "))
                return httpx.Response(200, json={"access_token": access})
            self.assertEqual(req.method, "GET")
            self.assertEqual(req.headers["WM_SEC.ACCESS_TOKEN"], access)
            self.assertNotIn("authorization", req.headers)
            r = responses.pop(0)
            return r if isinstance(r, httpx.Response) else httpx.Response(200, json=r)

        return Marketplace(1, transport=httpx.MockTransport(mock))

    def test_items_pages(self):
        def item(sku):
            return dict(sku=sku, productName="Lamp", price=dict(currency="USD", amount="12.50"))

        c = self.client(
            [dict(ItemResponse=[item("X")], nextCursor="next"), dict(ItemResponse=[item("Y")])]
        )
        data = c.fetch("products", 7)
        self.assertEqual([r["sku"] for r in data], ["X", "Y"])
        self.assertEqual(data[0]["price"], 1250)
        self.assertEqual(self.requests[-1].url.params["nextCursor"], "next")

    def test_order_filter_and_time(self):
        line = dict(
            lineNumber="1",
            item={"sku": "X"},
            orderLineQuantity={"amount": "2"},
            charges={
                "charge": [
                    dict(chargeType="PRODUCT", chargeAmount=dict(amount="25.00", currency="USD")),
                    dict(chargeType="SHIPPING", chargeAmount=dict(amount="2", currency="USD")),
                ]
            },
            orderLineStatuses={"orderLineStatus": [dict(status="Shipped")]},
        )
        order = dict(
            purchaseOrderId="PO",
            orderDate="2026-06-01T04:59:00Z",
            shippingInfo="private",
            customerEmailId="private",
            orderLines={"orderLine": [line]},
        )
        c = self.client([{"list": dict(meta={}, elements=dict(order=[order]))}])
        data = c.fetch("orders", 7)
        self.assertEqual(
            data,
            [
                dict(
                    po="PO",
                    line="1",
                    sku="X",
                    day="2026-05-31",
                    units=2,
                    sales=2500,
                    status="Shipped",
                )
            ],
        )
        line["orderLineStatuses"]["orderLineStatus"].append(dict(status="Cancelled"))
        with self.assertRaises(Invalid):
            list(order_rows(order))

    def test_wfs_no_on_hand_fallback(self):
        self.assertEqual(
            self.client([dict(payload=[dict(sku="X", availableToSellQty=0)])]).fetch("stock", 7)[0][
                "stock"
            ],
            0,
        )
        with self.assertRaises(Invalid):
            list(stock_rows([dict(sku="X", onHand=100)]))

    def test_denial_and_unknown_response_fail_closed(self):
        for r in [
            httpx.Response(403, text="private"),
            httpx.Response(302, headers={"Location": "https://example.com"}),
            dict(bad="private"),
        ]:
            with self.assertRaises(Invalid) as ctx:
                self.client([r]).fetch("products", 7)
            self.assertNotIn("private", str(ctx.exception))

    def test_repeated_cursor(self):
        page = dict(ItemResponse=[], nextCursor="same")
        with self.assertRaises(Invalid):
            self.client([page, page]).fetch("products", 7)

    def test_rate_limit_retry(self):
        retry = httpx.Response(429, headers={"Retry-After": "0"})
        data = self.client([retry, dict(payload=[dict(sku="A", availableToSellUnits="42")])]).fetch(
            "stock", 7
        )
        self.assertEqual(data[0]["stock"], 42)

    def test_wfs_live_pagination_and_partial_cancellation(self):
        from datetime import date

        line = dict(
            lineNumber="1",
            item=dict(sku="SKU"),
            orderLineQuantity=dict(amount="4"),
            orderLineStatuses=dict(
                orderLineStatus=[
                    dict(status="Cancelled", statusQuantity={"amount": "1"}),
                    dict(status="Shipped", statusQuantity={"amount": "3"}),
                ]
            ),
        )
        order = dict(
            purchaseOrderId="a", orderDate="2026-03-08T06:00:00Z", orderLines=dict(orderLine=[line])
        )
        page = {"list": dict(meta={"nextCursor": "?cursor=second"}, elements=dict(order=[order]))}
        end = {"list": dict(meta={}, elements=dict(order=[]))}
        data = self.client([page, end]).fetch(
            "orders", 1, through=date(2026, 3, 8), quantities_only=True
        )
        self.assertEqual(data[0]["units"], 3)
        self.assertEqual(data[0]["day"], "2026-03-08")
        params = self.requests[-2].url.params
        self.assertEqual(params["shipNodeType"], "WFSFulfilled")
        self.assertEqual(params["createdStartDate"], "2026-03-08T06:00:00Z")
        self.assertEqual(params["createdEndDate"], "2026-03-09T04:59:59.999Z")
        self.assertEqual(self.requests[-1].url.params["cursor"], "second")
        self.assertEqual(self.client([end]).fetch("orders", 1, quantities_only=True), [])
        line["orderLineQuantity"]["amount"] = "6"
        with self.assertRaises(Invalid):
            list(order_rows(order, quantities_only=True))

    def test_item_group(self):
        for key in ["variantGroupId", "variantGroupID"]:
            item = dict(sku="blue", productName="Bottle", price=dict(currency="USD", amount=9))
            item[key] = "bottles"
            self.assertEqual(
                self.client([dict(ItemResponse=[item])]).fetch("products", 1)[0]["parent"],
                "bottles",
            )
