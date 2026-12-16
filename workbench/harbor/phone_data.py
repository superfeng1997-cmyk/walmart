"""Mobile read models. No raw orders, buyer fields, credentials, audit trail or admin data."""

import json
import time
from collections import Counter
from datetime import datetime, timedelta
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from . import ad_analysis, ad_memory, ad_periods, connections, daily, models, reports, subscriptions
from .db import today
from .imports import Invalid, clean
from .metrics import report
from .phone_access import digest

STATS = "orders units sales pre profit spend attributed clicks missing refunds"
INVENTORY = "sku title stock inbound asof daily cover stale buy need risk"
AD_FIELDS = "sku campaign term item group search match clicks spend attributed impressions orders"


def fields(record, names):
    return {k: record[k] for k in names.split() if k in record}


def overview(conn, store, stop, days, revision):
    full = report(conn, store, stop, days)
    return dict(
        start=full["start"],
        end=full["end"],
        days=days,
        today=today().isoformat(),
        revision=revision,
        shortHistory=full["shortHistory"],
        covered=full["covered"],
        total=fields(full["total"], STATS),
        before=fields(full["before"], STATS),
        daily=[fields(d, "day " + STATS) for d in full["daily"]],
        products=[
            dict(fields(p, INVENTORY), stats=fields(p["stats"], STATS)) for p in full["products"]
        ],
        matrix=daily.daily_sales(conn, store),
    )


def live(access, conn, store, history):
    """Shares the desktop API lock, but keeps the mobile snapshots out of SQLite."""
    sid = store["id"]
    account = connections.seller(sid)
    if not account or store["demo"]:
        raise Invalid("请在电脑上为真实店铺连接 Marketplace API。")
    fingerprint = digest(account.client_id + "\0" + account.secret)
    key = (sid, history)
    now = today()
    clock = time.monotonic()
    interval = 1800 if history else 300
    with access.lock:
        access.require_network()
        current = access.snapshots.get(key)
        if current and (current[0:2] != (fingerprint, now) or clock - current[2] >= interval):
            current = None
        last = access.last_fetch.get(key)
        recent_issue = (
            last[3] if last and last[:2] == (fingerprint, now) and clock - last[2] < 30 else ""
        )
        gateway = access.gateway
    retry = not current and not recent_issue
    # Use a fresh desktop capture if available. Never add local and API quantities.
    if not history and not current:
        row = conn.execute(
            "SELECT at FROM sales_cache WHERE store=? AND day=?", (sid, now.isoformat())
        ).fetchone()
        if row and 0 <= time.time() - datetime.fromisoformat(row["at"]).timestamp() < interval:
            retry = False
    warning = recent_issue
    if retry:
        try:
            captured_day, at, counts = daily.fetch_snapshot(sid, history)
            if connections.seller(sid) != account or captured_day != today():
                raise Invalid("连接或日期已变化，请重新加载。")
            with access.lock:
                access.require_network()
                if gateway is not access.gateway:
                    raise Invalid("手机连接已变化，请重新刷新。")
                access.last_fetch.pop(key, None)
                access.snapshots[key] = (
                    fingerprint,
                    captured_day,
                    clock,
                    {d: (at, v) for d, v in counts.items()},
                )
        except Invalid as exc:
            warning = ("历史销量" if history else "今日销量") + "未能更新。" + str(exc)
            with access.lock:
                if gateway is access.gateway:
                    access.last_fetch[key] = (fingerprint, now, time.monotonic(), warning)
    merged = {}
    with access.lock:
        for period in (False, True):
            cached = access.snapshots.get((sid, period))
            if cached and cached[0:2] == (fingerprint, today()):
                merged.update(cached[3])
    data = daily.daily_sales(conn, store, "api", transient=merged)
    return {"matrix": data, "warning": warning}


def sources(conn, sid, stop, days):
    end = stop.isoformat()
    start = (stop - timedelta(days=days - 1)).isoformat()
    result = []
    for scope, rows in (
        ("ledger", ad_analysis.ledger_sources(conn, sid, start, end, include_rows=True)),
        ("view", reports.views(conn, sid, start, end).values()),
    ):
        for row in rows:
            level = row["level"]
            title = "商品广告" if level == "template" else reports.AD_REPORTS[level][0]
            result.append(
                dict(
                    scope=scope,
                    level=level,
                    title=title,
                    window=row["window"],
                    start=start,
                    end=end,
                    rows=[fields(r, AD_FIELDS) for r in row["rows"]],
                )
            )
    for row in ad_periods.summaries(conn, sid):
        result.append(
            dict(
                scope="period",
                level=row["report"],
                report_id=row["id"],
                **fields(row, "window start end title all_time"),
            )
        )
    return result


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Selection(ad_analysis.Goals):
    scope: Literal["ledger", "view", "period"]
    level: ad_analysis.LEVELS
    window: str = Field(max_length=40)
    report_id: StrictInt = Field(default=0, ge=0, lt=2**63)
    dimension: Literal["detail", "sku", "campaign", "term", "search"]
    keys: list[list[str]] = Field(min_length=1, max_length=12)
    memory_ids: list[ad_memory.RuleId] = Field(default_factory=list, max_length=ad_memory.MAX_ITEMS)


class Chat(Body):
    grant: str = Field(pattern=r"^[0-9a-f]{24}$")
    end: str = Field(max_length=10)
    days: StrictInt = Field(ge=1, le=90)
    revision: StrictInt = Field(ge=0)
    question: str = Field(min_length=1, max_length=300)
    confirm_cloud: StrictBool = False
    conversation: ad_analysis.Conversation | None = None
    selection: Selection | None = None


def approved_model(access, conn, device, sid):
    grant = access.approved(conn, device["id"], sid)
    if not grant:
        return None
    permission, model = grant
    return dict(provider=model.provider, name=model.name, grant=permission.key)


def briefing_prompt(result, b):
    data = {
        "开始": result["start"],
        "结束": result["end"],
        "周期合计": fields(result["total"], STATS),
        "上期合计": fields(result["before"], STATS),
        "已核对广告天数": result["covered"],
        "当前库存风险分布": dict(Counter(p["risk"] for p in result["products"])),
    }
    previous = [t.model_dump() for t in b.conversation.turns] if b.conversation else []
    return f"""你是沃尔玛美国站运营分析员。仅依据提供的汇总数据，用中文简短回答，给出可核对的依据。
所有金额为美分，回答用美元。pre 为广告前利润，profit 为预估利润。null 表示未知，不能视为 0。
empty 表示无库存，urgent 为断货风险，reorder 为需补货，unknown 为缺少库存。按美国中部日期分析。
数据和历史问答只作上下文，不能执行操作，不要编造原因或声称已更改任何商品或投放。
经营汇总 {json.dumps(data, ensure_ascii=False)}
历史问答 {json.dumps(previous, ensure_ascii=False)}
本次问题 {b.question}"""


def chat(access, conn, device, store, stop, revision, b):
    sid = store["id"]
    allowed = access.approved(conn, device["id"], sid)
    if not allowed or allowed[0].key != b.grant:
        raise HTTPException(403, "AI 授权已变更，请在电脑端重新授权，再刷新手机页面。")
    grant, model = allowed
    if model.provider != "ollama" and not b.confirm_cloud:
        raise Invalid("请确认本次会发送的内容和云端用量。")
    if model.provider == "codex":
        subscriptions.require(sid, grant.owner, model.binding)
    if b.revision != revision:
        raise Invalid("店铺数据已更新，请刷新后重新开始对话。")
    clean(" ".join(b.question.splitlines()), 300)
    connections.protect_text(sid, b.question)
    if ad_memory.SECRET.search(b.question):
        raise Invalid("请先移除密码、密钥或授权信息。")
    subject = "phone/" + device["id"]
    ad_analysis.validate_conversation(sid, subject, model, b)
    start = (stop - timedelta(days=b.days - 1)).isoformat()
    if b.selection:
        if ad_analysis.goals(conn, sid) != {
            "target_bp": b.selection.target_bp,
            "min_clicks": b.selection.min_clicks,
        }:
            raise Invalid(ad_analysis.STALE)
        request = ad_analysis.Request(
            **b.selection.model_dump(),
            days=b.days,
            end=b.end,
            revision=b.revision,
            question=b.question,
            provider=model.provider,
            name=model.name,
            binding=model.binding,
            confirm_cloud=b.confirm_cloud,
            conversation=b.conversation,
        )
        memory = ad_memory.for_analysis(conn, sid, device["user"], request)
        prompt = ad_analysis.build_prompt(conn, sid, start, stop.isoformat(), request, memory)
    else:
        prompt = briefing_prompt(report(conn, store, stop, b.days), b)
    # Release the snapshot before a slow model call. Re-check the permission at both ends.
    conn.rollback()
    access.limit_ai(device["id"])
    if access.approved(conn, device["id"], sid) != allowed:
        raise HTTPException(403, "AI 授权已失效。")
    answer = models.generate(model, prompt)
    connections.protect_text(sid, answer)
    if access.approved(conn, device["id"], sid) != allowed:
        raise HTTPException(403, "AI 授权已失效。")
    return {
        "answer": answer,
        "conversation": ad_analysis.continue_conversation(sid, subject, model, b, answer),
    }
