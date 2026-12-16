"""Shipped templates, web downloads and example-row handling share one format."""

import base64
import csv
import io
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient

from harbor import templates
from harbor.app import app
from harbor.imports import SPECS, parse

ROOT = Path(__file__).resolve().parents[1]


class Templates(unittest.TestCase):
    def test_csv_archive_and_examples_match(self):
        files = {p.name: p.read_bytes() for p in (ROOT / "templates").glob("*.csv")}
        self.assertEqual(set(files), {k + ".csv" for k in SPECS})
        specs = templates.specs()
        with ZipFile(io.BytesIO(templates.archive())) as archive:
            self.assertEqual(sorted(files), sorted(archive.namelist()))
            for kind, spec in specs.items():
                with self.subTest(kind=kind):
                    raw = files[kind + ".csv"]
                    self.assertEqual(archive.read(kind + ".csv"), raw)
                    self.assertEqual(raw, templates.content(kind).encode("utf-8-sig"))
                    text = raw.decode("utf-8-sig")
                    table = list(csv.reader(io.StringIO(text)))
                    self.assertEqual(table, [spec["fields"].split(","), spec["example"]])
                    self.assertEqual(len(table[0]), len(table[1]))
                    self.assertTrue(all(table[1]))
                    self.assertEqual(parse(kind, text)[0]["sku"], "EXAMPLE-LAMP-001")

    def test_only_unmodified_examples_are_excluded(self):
        values = parse("products", templates.content("products").replace("40.00", "35.55"))
        self.assertEqual(templates.exclude_sample("products", values), (values, False))
        self.assertEqual(values[0]["price"], 3555)

    def test_preview_and_commit_with_templates(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, HARBOR_DATA=temp, HARBOR_MODEL=""))
        c = self.enterContext(
            TestClient(app, base_url="http://localhost", headers={"X-Harbor": "1"})
        )
        c.post(
            "/api/setup",
            json=dict(name="模板测试", password=secrets.token_hex(), demo=False, store="试用店"),
        ).raise_for_status()
        session = c.get("/api/session").raise_for_status().json()
        self.assertEqual(base64.b64decode(session["templateArchive"]), templates.archive())
        for kind, spec in session["specs"].items():
            with self.subTest(kind=kind):
                raw = templates.content(kind)
                source = "upload" if kind in {"products", "ads"} else "csv"

                def preview(content):
                    if source == "upload":
                        content = base64.b64encode(content.encode("utf-8-sig")).decode()
                    return c.post(
                        "/api/1/preview", json=dict(kind=kind, source=source, content=content)
                    )

                only = preview(raw)
                self.assertEqual(only.status_code, 400)
                self.assertIn("只有模板示例", only.json()["detail"])
                changed = spec["sample"].replace("EXAMPLE-", "MY-")
                result = preview(raw + changed + "\n").raise_for_status().json()
                self.assertTrue(result["skipped_sample"])
                self.assertEqual(result["count"], 1)
                self.assertEqual(result["sample"][0]["sku"], "MY-LAMP-001")
                c.post("/api/1/commit", json={"token": result["token"]}).raise_for_status()
        c.post(
            "/api/1/coverage", json=dict(start="2026-01-05", end="2026-01-05", complete=True)
        ).raise_for_status()
        report = c.get("/api/1/report?days=1&end=2026-01-05").raise_for_status().json()
        self.assertEqual(len(report["products"]), 1)
        for key, amount in dict(sales=12000, units=3, pre=3100, profit=2500, settled=2300).items():
            self.assertEqual(report["total"][key], amount)
