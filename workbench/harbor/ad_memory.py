"""Explicit seller preferences. Never save a transcript or let a model write a rule."""

import json
import re
import secrets
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from .connections import protect_text
from .imports import Invalid, clean

MAX_ITEMS = 20
MAX_ACTIVE_CHARS = 2000
RuleId = Annotated[str, Field(pattern=r"^[0-9a-f]{24}$")]
STALE = "本店记忆已更新，请刷新页面后再操作。"
REVOKED = "本次使用的记忆已变更或不再适用，请刷新后重新生成解读。"
TEMP_ID = re.compile(r"[\[［]\s*[aA]\s*\d{2}\s*[\]］]")
SECRET = re.compile(
    r"(?:\bsk-[\w-]{14,}|\bbearer\s+\S{8,}|(?:api[ _-]?key|access[ _-]?token|client[ _-]?secret|密码|密钥)\s*[:=：]\s*\S+)",
    re.I,
)


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=300)
    focus: Literal["all", "overview", "cost", "growth", "terms"] = "all"
    enabled: StrictBool = True
    local_only: StrictBool = False


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: StrictInt = Field(ge=0)
    action: Literal["add", "edit", "delete", "toggle"]
    id: RuleId | None = None
    rule: Rule | None = None


def read(db, sid, uid):
    row = db.execute(
        "SELECT version,items FROM ad_memories WHERE store=? AND user=?", (sid, uid)
    ).fetchone()
    return (
        dict(version=row["version"], items=json.loads(row["items"]))
        if row
        else dict(version=0, items=[])
    )


def check_text(sid, text):
    text = clean(" ".join(text.splitlines()), 300)
    protect_text(sid, text)
    if SECRET.search(text):
        raise Invalid("请移除密码、密钥或授权信息后再保存。")
    if TEMP_ID.search(text):
        raise Invalid("投放编号仅在本次解读有效，请改写成下次也适用的规则。")
    return text


def change(db, sid, uid, update):
    memory = read(db, sid, uid)
    if update.version != memory["version"]:
        raise Invalid(STALE)
    items = memory["items"]
    index = next((i for i, r in enumerate(items) if r["id"] == update.id), None)
    if update.action == "add":
        if update.id is not None:
            raise Invalid("新增记忆不能指定已有编号。")
        if len(items) >= MAX_ITEMS:
            raise Invalid("每店最多保存 20 条记忆，请先整理已有内容。")
    elif index is None:
        raise Invalid(STALE)
    if (update.action in ("add", "edit")) != (update.rule is not None):
        raise Invalid("请检查记忆内容和操作。")
    if update.action == "delete":
        del items[index]
    else:
        if update.action == "toggle":
            rule = {**items[index], "enabled": not items[index]["enabled"]}
        else:
            rule = update.rule.model_dump()
            rule["text"] = check_text(sid, rule["text"])
            if index is not None and items[index] == {**rule, "id": update.id}:
                return memory
        if rule["enabled"] and update.action == "toggle":
            check_text(sid, rule["text"])
        if any(
            i != index
            and item["text"].casefold() == rule["text"].casefold()
            and item["focus"] == rule["focus"]
            for i, item in enumerate(items)
        ):
            raise Invalid("相同范围已有这条记忆，请直接编辑或启用。")
        # The browser approves immutable versions, never mutable positions. Changes
        # revoke the previous ID even when a rule is later re-enabled.
        rule["id"] = secrets.token_hex(12)
        if index is None:
            items.append(rule)
        else:
            items[index] = rule
    if sum(len(r["text"]) for r in items if r["enabled"]) > MAX_ACTIVE_CHARS:
        raise Invalid("启用的记忆合计最多 2,000 字，请精简或停用部分内容。")
    memory["version"] += 1
    db.execute(
        """INSERT INTO ad_memories(store,user,version,items) VALUES(?,?,?,?)
        ON CONFLICT(store,user) DO UPDATE SET version=excluded.version,items=excluded.items""",
        (sid, uid, memory["version"], json.dumps(items, ensure_ascii=False, separators=(",", ":"))),
    )
    return memory


def for_analysis(db, sid, uid, request):
    ids = request.memory_ids
    if not ids:
        return []
    eligible = {
        r["id"]: r["text"]
        for r in read(db, sid, uid)["items"]
        if r["enabled"]
        and r["focus"] in ("all", request.focus)
        and (request.provider == "ollama" or not r["local_only"])
    }
    if len(set(ids)) != len(ids) or any(i not in eligible for i in ids):
        raise Invalid(REVOKED)
    # Do not send the IDs, stored account details or other scopes to the provider.
    return [check_text(sid, eligible[i]) for i in ids]
