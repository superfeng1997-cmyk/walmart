"""Personal brief layouts per shop. Manual values belong to one exact report period."""

import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from .connections import protect_text
from .imports import Invalid, clean

BASE = {
    "sales",
    "units",
    "orders",
    "cancelled",
    "goods",
    "fees",
    "refunds",
    "pre",
    "profit",
    "spend",
    "clicks",
    "attributed",
    "settled",
    "net",
}
METRICS = BASE | {
    "margin",
    "average",
    "acos",
    "roas",
    "tacos",
    "cpc",
    "daily",
    "perUnit",
    "available",
    "stockout",
    "buy",
    "losses",
    "unpublished",
}
SECTIONS = {"urgent", "loss", "fall", "waste", "unpub"}


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Extra(Form):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{5,48}$")
    name: str = Field(min_length=1, max_length=36)
    op: Literal["divide", "percent", "plus", "minus", "number", "note"]
    left: str = ""
    right: str = ""
    unit: str = Field(default="", max_length=10)
    rule: Literal["", "gt", "lt"] = ""
    threshold: str = Field(default="", max_length=20)


class Layout(Form):
    metrics: list[str] = Field(max_length=len(METRICS))
    sections: list[str] = Field(max_length=len(SECTIONS))
    custom: list[Extra] = Field(max_length=24)
    ad_reports: list[StrictInt] = Field(default_factory=list, max_length=2)


class Update(Form):
    end: str
    days: StrictInt
    version: StrictInt = Field(ge=0)
    layout: Layout
    entries: dict[str, str] = Field(default_factory=dict, max_length=24)


def read(db, sid, uid, start, end):
    settings = db.execute(
        "SELECT layout,version FROM brief_settings WHERE store=? AND user=?", (sid, uid)
    ).fetchone()
    if not settings:
        return {"layout": None, "version": 0, "entries": {}}
    row = db.execute(
        "SELECT entries FROM brief_entries WHERE store=? AND user=? AND start=? AND end=?",
        (sid, uid, start, end),
    ).fetchone()
    layout = json.loads(settings["layout"])
    # Older layouts may select the retired task counter. Leave the stored layout intact.
    layout["metrics"] = [key for key in layout["metrics"] if key in METRICS]
    if not any(layout.get(key) for key in ("metrics", "sections", "custom", "ad_reports")):
        return {"layout": None, "version": settings["version"], "entries": {}}
    allowed = {f["id"] for f in layout["custom"] if f["op"] in {"number", "note"}}
    values = json.loads(row["entries"]) if row else {}
    return dict(
        layout=layout,
        version=settings["version"],
        entries={k: v for k, v in values.items() if k in allowed},
    )


def validate(update):
    layout = update.layout
    for values, pool in ((layout.metrics, METRICS), (layout.sections, SECTIONS)):
        if len(set(values)) != len(values) or not set(values) <= pool:
            raise Invalid("请选择不重复的内置指标和提醒。")
    if not (layout.metrics or layout.custom or layout.sections or layout.ad_reports):
        raise Invalid("请至少保留一个指标、汇报项或提醒。")
    used, labels, manual = set(), set(), {}
    for f in layout.custom:
        f.name = clean(f.name, 36)
        if f.id in used or f.name.casefold() in labels:
            raise Invalid("自定义汇报项的名称和编号不能重复。")
        used.add(f.id)
        labels.add(f.name.casefold())
        if f.op in ("number", "note"):
            if f.left or f.right:
                raise Invalid("手填汇报项不可设置计算公式。")
            manual[f.id] = f.op
        elif f.left not in BASE or f.right not in BASE:
            raise Invalid("请选择两个可计算的指标。")
        if f.unit:
            f.unit = clean(f.unit, 10)
        if f.rule and (f.op == "note" or not numeric(f.threshold)):
            raise Invalid("提醒阈值必须是数字。")
        if not f.rule:
            f.threshold = ""
    for key, value in update.entries.items():
        if key not in manual:
            raise Invalid("手填内容与当前简报设置不匹配。")
        if not value:
            continue
        if manual[key] == "number" and not numeric(value):
            raise Invalid("手填数值请使用最多 4 位小数的有效数字。")
        if len(value) > 600 or any(ord(c) < 32 and c != "\n" for c in value):
            raise Invalid("汇报内容最多 600 字，请勿使用控制字符。")


def numeric(text):
    return bool(re.fullmatch(r"-?[0-9]{1,12}(?:\.[0-9]{1,4})?", text))


def save(db, sid, uid, start, end, update):
    validate(update)
    data = update.layout.model_dump_json()
    values = json.dumps(update.entries, ensure_ascii=False)
    protect_text(
        sid,
        "\n".join(
            [f.name + "\n" + f.unit for f in update.layout.custom] + list(update.entries.values())
        ),
    )
    db.execute("BEGIN IMMEDIATE")
    reports = update.layout.ad_reports
    if len(set(reports)) != len(reports) or any(
        not 0 < key < 2**63
        or not db.execute("SELECT 1 FROM ad_periods WHERE store=? AND id=?", (sid, key)).fetchone()
        for key in reports
    ):
        raise Invalid("请选择本店的整段广告报表，最多附两份。")
    previous = read(db, sid, uid, start, end)
    if previous["version"] != update.version:
        raise Invalid("此店铺的个人简报已经修改，请刷新后重新编辑。")
    db.execute(
        """INSERT INTO brief_settings(store,user,layout,version)
        VALUES(?,?,?,?) ON CONFLICT(store,user) DO UPDATE SET
        layout=excluded.layout,version=excluded.version""",
        (sid, uid, data, update.version + 1),
    )
    db.execute(
        """INSERT INTO brief_entries VALUES(?,?,?,?,?)
        ON CONFLICT(store,user,start,end) DO UPDATE SET entries=excluded.entries""",
        (sid, uid, start, end, values),
    )
    db.commit()
    return read(db, sid, uid, start, end)
