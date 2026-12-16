"use strict";

// Formulas have two predefined operands. No source code or arbitrary expressions are evaluated.
const briefing = (() => {
  const labels = {
    sales: "商品销售额",
    orders: "有效订单",
    units: "销量",
    cancelled: "整单取消",
    average: "客单价",
    daily: "日均销量",
    perUnit: "件均售价",
    goods: "货品成本",
    fees: "平台与履约费",
    refunds: "退款净损失",
    pre: "广告前利润",
    profit: "预估利润",
    margin: "利润率",
    net: "净回款",
    settled: "结算口径利润",
    spend: "广告花费",
    clicks: "广告点击",
    attributed: "归因销售额",
    acos: "ACOS",
    tacos: "TACOS",
    roas: "ROAS",
    cpc: "平均 CPC",
    available: "当前可售件数",
    stockout: "当前缺货 SKU",
    buy: "建议补货件数",
    losses: "预估亏损 SKU",
    unpublished: "待查发布状态",
    overdue: "当前逾期任务",
  };
  const groups = [
    ["销售", "sales orders units cancelled average daily perUnit"],
    ["成本与利润", "goods fees refunds pre profit margin net settled"],
    ["广告", "spend clicks attributed acos tacos roas cpc"],
    ["商品与跟进", "available stockout buy losses unpublished overdue"],
  ];
  const sections = {
    urgent: "可售库存风险",
    loss: "单品亏损",
    fall: "销售额下降超 30%",
    waste: "高点击无归因",
    unpub: "发布状态异常",
  };
  const defaults = {
    metrics: ["sales", "orders", "profit", "margin"],
    sections: Object.keys(sections),
    custom: [],
    ad_reports: [],
  };
  const ops = {
    divide: "相除 ÷",
    percent: "占比 ÷ × 100%",
    minus: "相减 −",
    plus: "相加 +",
    number: "手填数值",
    note: "文字汇报",
  };
  const inputs =
    "sales orders units cancelled goods fees refunds pre profit net settled spend clicks attributed".split(
      " ",
    );
  const currency = new Set(
    "sales average perUnit goods fees refunds pre profit net settled spend attributed cpc".split(" "),
  );
  const pct = new Set(["margin", "acos", "tacos"]);
  const adMetrics = new Set(["spend", "clicks", "attributed", "acos", "tacos", "roas", "cpc"]);
  const usesAds = (key) => adMetrics.has(key) || ["profit", "margin", "settled", "losses"].includes(key);
  const symbols = { divide: "÷", percent: "÷", plus: "+", minus: "−" };
  const demo = { entries: new Map(), layout: null };
  const range = () => R.start + "_" + R.end;
  const settings = () =>
    offline ? { layout: demo.layout, entries: demo.entries.get(range()) || {} } : R.brief;
  const layout = () => settings()?.layout || defaults;
  const entries = () => settings()?.entries || {};
  const div = (a, b, f = 1) => (a == null || !b ? null : (a / b) * f);
  const typeOf = (k) => (currency.has(k) ? "USD" : pct.has(k) ? "%" : "");
  function metricValue(key, prior = false) {
    const t = prior ? R.before : R.total;
    if (prior && !hasComparison()) return null;
    if (adMetrics.has(key) && (prior ? R.priorCovered : R.covered) !== R.days) return null;
    if (["goods", "fees"].includes(key) && t.missing) return null;
    if (key === "net" && t.unmatched) return null;
    if (inputs.includes(key)) return t[key] == null ? null : t[key] / (currency.has(key) ? 100 : 1);
    switch (key) {
      case "margin":
        return div(t.profit, t.sales, 100);
      case "average":
        return div(t.sales, t.orders, 0.01);
      case "daily":
        return div(t.units, R.days);
      case "perUnit":
        return div(t.sales, t.units, 0.01);
      case "acos":
        return div(t.spend, t.attributed, 100);
      case "tacos":
        return div(t.spend, t.sales, 100);
      case "roas":
        return div(t.attributed, t.spend);
      case "cpc":
        return div(t.spend, t.clicks, 0.01);
      case "losses":
        return t.profit == null
          ? null
          : R.products.filter((p) => (prior ? p.before : p.stats).profit < 0).length;
    }
    if (prior || !R.products.length) return null;
    if (key === "overdue")
      return R.tasks.filter((t) => t.due < session.today && t.state !== "done").length;
    if (key === "unpublished") return R.products.filter(unpublished).length;
    if (R.products.some((p) => p.stock == null)) return null;
    if (key === "stockout") return R.products.filter((p) => !p.stock).length;
    if (key === "available") return R.products.reduce((n, p) => n + p.stock, 0);
    if (key === "buy") return R.products.reduce((n, p) => n + (p.buy || 0), 0);
    return null;
  }
  function calculate(f, current, prior = false) {
    if (f.op === "note") return current || "";
    if (f.op === "number") return prior || current == null || current === "" ? null : Number(current);
    const x = metricValue(f.left, prior),
      y = metricValue(f.right, prior);
    if (x == null || y == null) return null;
    if (f.op === "plus") return x + y;
    if (f.op === "minus") return x - y;
    if (f.op === "percent") return div(x, y, 100);
    return div(x, y);
  }
  function formatted(value, unit = "") {
    if (value == null || value === "") return "—";
    if (typeof value === "string") return value;
    if (!Number.isFinite(value)) return "—";
    if (unit === "USD" || unit === "$") return usd(value * 100);
    return num(value) + (unit === "%" ? "%" : unit ? " " + unit : "");
  }
  function extraRow(f, value = entries()[f.id]) {
    const result = calculate(f, value);
    const unit = f.op === "percent" ? "%" : f.unit;
    const rule = f.rule
      ? (f.rule === "lt" ? "低于 " : "高于 ") + formatted(Number(f.threshold), unit)
      : "";
    const alarm =
      !!rule &&
      result != null &&
      (f.rule === "lt" ? result < Number(f.threshold) : result > Number(f.threshold));
    const expression = symbols[f.op]
      ? labels[f.left] +
        " " +
        symbols[f.op] +
        " " +
        labels[f.right] +
        (f.op === "percent" ? " × 100%" : "")
      : ops[f.op];
    return {
      id: f.id,
      name: f.name,
      result,
      unit,
      op: f.op,
      prev: calculate(f, null, true),
      rule,
      alarm,
      expression,
    };
  }
  function rows() {
    return [
      ...layout().metrics.map((k) => ({
        name: labels[k],
        result: metricValue(k),
        prev: metricValue(k, true),
        unit: typeOf(k),
        expression: ["available", "stockout", "buy", "unpublished", "overdue"].includes(k)
          ? "当前快照"
          : "报表周期",
        key: k,
      })),
      ...layout().custom.map((f) => extraRow(f)),
    ];
  }
  function actions() {
    return (
      btn("brief-export", "导出简报", "download") +
      (canWrite() ? btn("brief-settings", "自定义简报", "connections", "primary") : "")
    );
  }
  function card(r) {
    const isNote = r.op === "note";
    const value = formatted(r.result, r.unit);
    const detail = r.id
      ? r.expression
      : r.expression === "当前快照"
        ? "当前快照"
        : r.result != null && r.prev != null && r.prev !== 0
          ? "较上期 " + delta(r.result, r.prev)
          : "所选周期";
    return `<article class="brief-tile ${isNote ? "brief-note" : ""} ${r.alarm ? "brief-alarm" : ""}" data-indicator="${esc(r.key || r.id)}">
   <div class="row"><span class="fill">${esc(r.name)}</span>${r.id && canWrite() ? bare("brief-edit", "编辑 " + r.name, "edit", r.id) : ""}</div>
   ${isNote ? `<p>${esc(r.result || "本期尚未填写")}</p>` : `<strong>${esc(value)}</strong>`}
   <div class="row wrap"><small>${detail}</small>${r.rule ? pill((r.alarm ? "提醒 · " : "") + r.rule, r.alarm ? "orange" : "grey") : ""}</div>
   </article>`;
  }
  function attachments() {
    return (R.adPeriods || []).filter((m) => (layout().ad_reports || []).includes(m.id));
  }
  function summary() {
    const data = rows();
    const alarms = data.filter((r) => r.alarm).length;
    const pendingAds =
      R.covered < R.days &&
      (layout().metrics.some(usesAds) ||
        layout().custom.some((f) => usesAds(f.left) || usesAds(f.right)));
    return `<section class="panel box brief-summary">
    <div class="row wrap"><div class="fill"><h2>本期摘要</h2><small>${R.start} 至 ${R.end}　·　${offline ? "演示设置仅当前页面有效" : "个人简报 · 当前店铺"}</small></div>
    ${alarms ? pill(alarms + " 项达到提醒条件", "orange") : ""}${canWrite() ? btn("brief-add", "添加汇报项", "plus") : ""}</div>
    ${data.length ? `<div class="brief-tiles">${data.map(card).join("")}</div>` : ""}
    ${pendingAds ? hint(`已确认 ${R.covered} / ${R.days} 天广告数据。请到「数据中心 → 广告数据完整性」核对，相关指标暂时留空。`, "amber") : ""}
    ${integrations.question()}</section>
    ${attachments()
      .map(
        (m) => `<section class="panel brief-attachment"><div class="row wrap">
      ${pill("广告附表", "blue")}<b class="fill">${esc(adPeriods.label(m))}</b>${link("brief-ad", "看明细", m.id)}
      </div><small>按原表时间独立统计，不与本期指标或其他附表相加。</small>${adPeriods.overview(m)}</section>`,
      )
      .join("")}`;
  }
  function check(key, caption, group, chosen) {
    return `<label class="check"><input type="checkbox" name="${group}" value="${key}" ${chosen.includes(key) ? "checked" : ""}>${esc(caption)}</label>`;
  }
  function choose() {
    const current = layout();
    dialog(
      "自定义简报",
      `<form id="brief-settings" class="stack">
  <div class="brief-subtitle"><strong>${esc(store.name)} · 汇报指标</strong>${link("brief-default", "恢复默认勾选")}</div>
  ${groups
    .map(
      ([title, keys]) =>
        `<div><h3>${title}</h3><div class="brief-choices">${keys
          .split(" ")
          .map((k) => check(k, labels[k], "metrics", current.metrics))
          .join("")}</div></div>`,
    )
    .join("")}
  <div><h3>简报中的提醒</h3><div class="brief-choices">${Object.entries(sections)
    .map(([k, label]) => check(k, label, "sections", current.sections))
    .join("")}</div></div>
  ${R.adPeriods?.length ? `<div><h3>附加整段广告报表 · 最多 2 份</h3><small>附表始终显示自己的日期，不随本期日期改变。</small><div class="brief-report-list">${R.adPeriods.map((m) => check(m.id, adPeriods.label(m), "ad_reports", current.ad_reports || [])).join("")}</div></div>` : ""}
  <small>${offline ? "演示设置会在刷新后重置。" : "勾选内容按登录账号和店铺保存，仅自己可见。"}勾选外的指标可在简报中点「添加汇报项」，支持公式、数值和文字。</small>
  ${submit("应用设置")}</form>`,
      true,
    );
  }
  const newId = () =>
    "custom_" + Array.from(crypto.getRandomValues(new Uint32Array(3)), (v) => v.toString(36)).join("");
  function editor(id) {
    const f = layout().custom.find((x) => x.id === id);
    if (!f && layout().custom.length >= 24)
      throw Error("最多添加 24 个汇报项，可先移除不再使用的项目。");
    dialog(
      f ? "编辑汇报项" : "添加汇报项",
      `<form class="stack" id="brief-edit" data-id="${esc(f?.id || "")}">
    <div class="formgrid">
    ${field("指标或汇报名称", "label", f?.name || "", "text", 'required maxlength="36" placeholder="如 每单广告费 / 新品计划"')}
    ${select("汇报方式", "op", Object.entries(ops), f?.op || "divide")}</div>
    <div id="brief-editor" class="stack"></div>
    <div id="brief-result" role="status"></div>
    <small>${offline ? "演示期间请使用模拟数据。" : "仅当前账号、当前店铺可见。"}设置跨周期保留，手填数字和文字仅用于 ${R.start} 至 ${R.end}。自定义内容不会自动发送给 AI。</small>
    ${submit("保存汇报项")}${f ? btn("brief-remove", "移除此项", "", "link danger-link", f.id) : ""}
   </form>`,
      true,
    );
    drawEditor(f);
  }
  function drawEditor(f) {
    const op = $("#brief-edit [name=op]").value;
    const same = f?.op === op,
      options = inputs.map((k) => [k, labels[k]]);
    const val = same ? entries()[f.id] || "" : "";
    const content =
      op === "note"
        ? `<label>本期汇报内容<textarea rows="4" maxlength="600" name="entry" placeholder="输入推广进展、异常原因或下周计划">${esc(val)}</textarea></label>`
        : `<div class="formgrid">${
            op === "number"
              ? field("本期数值", "entry", val, "number", 'step="0.0001" placeholder="留空表示未录入"')
              : select("第一个指标", "left", options, same ? f.left : "spend") +
                select("第二个指标", "right", options, same ? f.right : "orders")
          }
    ${op === "percent" ? "" : field("显示单位", "unit", same ? f.unit : op === "number" ? "" : "USD", "text", 'maxlength="10" placeholder="如 USD、件、%"')}</div>
    <div class="formgrid">${select(
      "提醒条件",
      "rule",
      [
        ["", "不提醒"],
        ["gt", "高于"],
        ["lt", "低于"],
      ],
      same ? f.rule : "",
    )}
    ${field("阈值", "threshold", same ? f.threshold : "", "number", 'step="0.0001" placeholder="如 20，百分比填 20"')}</div>`;
    $("#brief-editor").innerHTML = content;
    renderExample();
  }
  function edited() {
    const form = $("#brief-edit");
    const values = Object.fromEntries(new FormData(form));
    const {
      op,
      entry = "",
      label,
      rule = "",
      threshold = "",
      unit = "",
      left = "",
      right = "",
    } = values;
    return {
      entry: entry.trim(),
      item: {
        id: form.dataset.id,
        name: label.trim(),
        op,
        rule,
        threshold: rule ? threshold : "",
        unit: unit.trim(),
        left,
        right,
      },
    };
  }
  function renderExample() {
    const form = $("#brief-edit");
    if (!form) return;
    const threshold = form.elements.threshold;
    if (threshold) {
      threshold.disabled = !form.elements.rule.value;
      threshold.required = !threshold.disabled;
    }
    const { item, entry } = edited();
    const row = extraRow(item, entry);
    $("#brief-result").textContent =
      item.op === "note"
        ? ""
        : row.expression +
          "　·　本期预览　" +
          formatted(row.result, row.unit) +
          (row.result == null ? (item.op === "number" ? "　尚未填写" : "　数据不全或分母为零") : "");
  }
  async function save(next, values) {
    if (!canWrite()) throw Error("只读账号无法保存。");
    if (!next.metrics.length && !next.custom.length && !next.sections.length && !next.ad_reports?.length)
      throw Error("请至少保留一项。");
    if (offline) {
      demo.layout = next;
      demo.entries.set(range(), values);
    } else {
      R.brief = await api(path("brief"), {
        days,
        end,
        version: R.brief.version,
        layout: next,
        entries: values,
      });
    }
    modal.close();
    paint();
    toast(offline ? "已应用到本次演示" : "已保存个人简报");
  }
  async function submitForm(form) {
    const next = structuredClone(layout()),
      values = { ...entries() };
    if (form.id === "brief-settings") {
      const fd = new FormData(form);
      next.metrics = fd.getAll("metrics");
      next.sections = fd.getAll("sections");
      next.ad_reports = fd.getAll("ad_reports").map(Number);
      if (next.ad_reports.length > 2) throw Error("最多附两份广告报表。");
    } else if (form.id === "brief-remove") {
      const id = form.dataset.id;
      next.custom = next.custom.filter((f) => f.id !== id);
      delete values[id];
    } else {
      const { entry, item } = edited();
      if (
        !item.name ||
        next.custom.some((f) => f.id !== item.id && f.name.toLowerCase() === item.name.toLowerCase()) ||
        Object.values(labels).includes(item.name)
      )
        throw Error("请输入不重复的名称。");
      const index = next.custom.findIndex((f) => f.id === item.id);
      if (index !== -1) {
        const old = next.custom[index];
        delete values[old.id];
        if (old.op !== item.op) item.id = newId();
        next.custom[index] = item;
      } else {
        item.id = newId();
        next.custom.push(item);
      }
      if (["number", "note"].includes(item.op)) values[item.id] = entry;
    }
    return save(next, values);
  }
  function exportBrief() {
    const content = [["店铺", "开始日期", "结束日期", "项目", "数值或内容", "口径", "提醒条件", "提醒"]];
    const add = (...r) => content.push([store.name, R.start, R.end, ...r]);
    for (const r of rows())
      add(r.name, formatted(r.result, r.unit), r.expression, r.rule || "", r.alarm ? "需关注" : "");
    for (const m of attachments()) {
      for (const [key, value] of [
        ["广告花费", usd(m.spend)],
        ["归因销售额", usd(m.attributed)],
        ["曝光", num(m.impressions)],
        ["点击", num(m.clicks)],
        ["广告订单", num(m.orders)],
        ["广告销量", num(m.units)],
        ["ACOS", ratio(m.spend, m.attributed)],
        ["ROAS", num(m.spend ? m.attributed / m.spend : null)],
      ])
        content.push([
          store.name,
          m.start || adPeriods.range(m),
          m.end || "",
          m.title + " · " + key,
          value,
          "独立附表 · 归因窗口 " + m.window,
          "",
          "",
        ]);
    }
    for (const section of $$(".brief-advice")) {
      const title = section.querySelector("h2").textContent;
      add(title, section.querySelector(".pill").textContent, "符合条件总数", "", "");
      for (const row of section.querySelectorAll(".advice"))
        add(
          title,
          row.querySelector(".link").textContent + " · " + row.querySelector("span").textContent,
          "页面展示的重点项",
          "",
          "",
        );
    }
    download(
      `Harbor-${store.id}-运营简报-${R.start}-${R.end}`,
      content.map((r) => csvRow(r, true)).join("\r\n"),
    );
  }
  function act(k, v) {
    if (k === "brief-export") return exportBrief();
    if (k === "brief-ad") {
      go("ads");
      return adPeriods.open(v);
    }
    if (!canWrite()) return;
    if (k === "brief-settings") return choose();
    if (k === "brief-add" || k === "brief-edit") return editor(v);
    if (k === "brief-default")
      for (const el of $$("#brief-settings input[type=checkbox]"))
        el.checked = defaults[el.name].includes(el.value);
    if (k === "brief-remove")
      return dialog(
        "移除汇报项",
        `<form id="brief-remove" class="stack" data-id="${esc(v)}"><p>此项将从本店所有报表日期的个人简报中移除，历史填写内容也将不可见。</p>${submit("确认移除")}</form>`,
      );
  }
  document.addEventListener("change", ({ target }) => {
    if (!target.closest("#brief-edit")) return;
    if (target.name === "op")
      return drawEditor(layout().custom.find((x) => x.id === target.form.dataset.id));
    renderExample();
  });
  document.addEventListener("input", ({ target }) => {
    if (target.closest("#brief-edit") && target.name !== "op") renderExample();
  });
  return { actions, summary, act, submitForm, section: (key) => layout().sections.includes(key) };
})();
