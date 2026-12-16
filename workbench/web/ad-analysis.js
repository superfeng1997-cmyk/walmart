"use strict";

// Only one source can be analyzed at a time. Archived reports own their date range.
const adAnalysis = (() => {
  const { labels, dims } = adMetrics;
  const providers = {
    ollama: "本机 Ollama",
    codex: "ChatGPT · Codex",
    openai: "OpenAI",
    deepseek: "DeepSeek",
  };
  const focusLabels = adMemory.focuses;
  let state = null;
  const clear = () => {
    state = null;
  };
  function sources() {
    const ledgers = R.adLedgers?.length ? R.adLedgers : [{ level: "template", window: "未注明" }];
    const daily = ledgers.map((m) => ({
      scope: "ledger",
      level: m.level,
      window: m.window,
      key: "ledger|" + m.level + "|" + m.window,
      label:
        m.level === "template"
          ? "商品广告 · 按日"
          : session.adReports[m.level][0] + " · 按日 · " + m.window,
      rows: m.rows || R.terms,
    }));
    for (const [key, m] of Object.entries(R.adViews || {})) {
      daily.push({
        scope: "view",
        key: "view|" + key,
        level: m.level,
        window: m.window,
        label: session.adReports[m.level][0] + " · 独立日报 · " + m.window,
        rows: m.rows,
      });
    }
    return daily.concat(
      (R.adPeriods || []).map((m) => ({
        key: "period|" + m.id,
        level: m.report,
        scope: "period",
        window: m.window,
        label: adPeriods.label(m) + (m.start || m.all_time ? "" : " · #" + m.id),
        meta: m,
      })),
    );
  }
  const isCurrent = (s) =>
    s === state && s.report === R && s.shop === store && page === "adAnalysis";
  const range = (s) => (s.src.meta ? adPeriods.range(s.src.meta) : R.start + " 至 " + R.end);
  function clearTable() {
    filter = term = orderBy = "";
    pageNo = 0;
    desc = true;
  }
  function compute(s) {
    s.dimensions = adMetrics.dimensions(s.src.rows);
    if (!s.dimensions.includes(s.dimension)) s.dimension = "detail";
    s.data = adMetrics.analyze(s.src.rows, s.dimension, R.adGoals);
    s.answer = null;
    s.products = new Map(R.products.map((p) => [p.sku, p]));
    clearTable();
  }
  async function readPeriod(s) {
    try {
      const id = s.src.meta.id;
      const data = offline ? offline.period(id) : await api(path("ad-periods/" + id));
      if (!isCurrent(s)) return;
      s.src.rows = data.rows;
      compute(s);
    } catch (error) {
      if (!isCurrent(s)) return;
      s.error = error.message;
    }
    if (isCurrent(s)) paint();
  }
  function create(src, choices, dimension = "detail") {
    const s = (state = { src, choices, dimension, shop: store, report: R });
    clearTable();
    if (src.rows) compute(s);
    else Promise.resolve().then(() => readPeriod(s));
    return s;
  }
  function fromAds(period, selectedTab) {
    const choices = sources();
    const key = period ? "period|" + period.id : "view|" + selectedTab;
    const src = choices.find((m) => m.key === key);
    if (!src) return;
    if (period) src.rows = period.rows;
    create(src, choices);
  }
  function current() {
    if (state && isCurrent(state)) return state;
    const choices = sources();
    // A date change must never silently select a file for all time.
    const src =
      state && state.shop === store
        ? choices.find((m) => m.key === state.src.key) || choices[0]
        : choices.find((m) => m.rows?.length || m.meta) || choices[0];
    return create(src, choices, state?.dimension);
  }
  function actions() {
    const s = current();
    return (
      (s.src.meta ? pill("整段 · " + range(s), "blue") : reportPeriod.button()) +
      adMemory.button() +
      btn("analysis-help", "分析口径", "info") +
      (s.data?.items.length ? btn("analysis-export", "导出建议", "download") : "")
    );
  }
  function sourceBar(s) {
    const goals = R.adGoals,
      options = s.dimensions || ["detail"];
    const source = `<label class="aa-source"><span>数据来源</span><select id="analysis-source" title="${esc(s.src.label)}">${opts(
      s.choices.map((m) => [m.key, m.label]),
      s.src.key,
    )}</select></label>`;
    const dimension = `<label><span>分析维度</span><select id="analysis-dimension">${opts(
      options.map((k) => [k, dims[k]]),
      s.dimension,
    )}</select></label>`;
    return `<section class="panel aa-scope">${source}${dimension}
      <button class="aa-goals" data-action="analysis-goals">${icon("connections", 16)}目标 ACOS ${num(goals.target_bp / 100)}%<i></i>最低 ${num(goals.min_clicks)} 次点击</button>
      ${btn("analysis-raw", "广告表现", "ads")}</section>`;
  }
  function scopeNote(s) {
    const m = s.src;
    const win =
      "归因窗口 " +
      (m.window === "未注明" || m.window === "报表默认" || m.window === "手动指定"
        ? "待核实"
        : m.window);
    if (m.scope === "period") return range(s) + " · " + win + " · 按原表独立统计";
    if (m.scope === "view") return range(s) + " · " + win + " · 独立日报";
    return (
      range(s) +
      " · " +
      win +
      " · 广告覆盖已核对 " +
      R.covered +
      "/" +
      days +
      " 天" +
      (R.adLedgers?.length > 1 ? " · 本期有多种口径，已拆分" : "")
    );
  }
  function summary(s) {
    const { total: t, review } = s.data;
    return `<div class="aa-totals">${stats([
      ["广告花费", usd(t.spend), num(t.clicks) + " 次点击 · CPC " + usd(t.cpc)],
      ["归因销售额", usd(t.attributed), "ROAS " + (t.roas == null ? "—" : t.roas.toFixed(2))],
      ["ACOS", ratio(t.spend, t.attributed), "目标 " + num(R.adGoals.target_bp / 100) + "%"],
      [
        "需复核花费",
        usd(review.spend),
        num(review.count) + " 组 · 占花费 " + ratio(review.spend, t.spend),
      ],
    ])}</div>`;
  }
  const buckets = [
    ["zero", "高点击无归因", "#ed7665"],
    ["high", "ACOS 超标", "#f4b04d"],
    ["good", "ACOS 达标", "#2ca790"],
    ["rest", "其他", "#b1bfd6"],
  ];
  function distribution(d) {
    const parts = buckets.map(([key, name, color]) => {
      const keys = key === "rest" ? ["check", "low", "idle"] : [key];
      const spend = keys.reduce((sum, k) => sum + d.categories[k].spend, 0);
      return { key, name, color, spend };
    });
    return `<div class="aa-distrib"><h2>花费分布</h2>
      <div class="aa-bar" aria-hidden="true">${parts.map((p) => (p.spend ? `<i style="background:${p.color};width:${(p.spend * 100) / d.total.spend}%"></i>` : "")).join("")}</div>
      <div class="aa-legend">${parts.map((p) => `<button data-action="analysis-filter" data-v="${p.key}" title="筛选${p.name} · ${ratio(p.spend, d.total.spend)}"><i style="background:${p.color}"></i>${p.name}<b>${usd(p.spend)}</b></button>`).join("")}</div></div>`;
  }
  function review(s) {
    const d = s.data,
      c = d.categories,
      goals = R.adGoals;
    let title = "当前没有超标或高点击无归因的投放",
      text = "继续核对归因窗口、库存和利润，达标的投放可优先复盘。";
    if (d.review.count) {
      title = `优先复核 ${num(d.review.count)} 组投放`;
      const parts = [];
      if (c.zero.count)
        parts.push(
          `${num(c.zero.count)} 组点击已达 ${num(goals.min_clicks)} 次，仍无归因销售，花费 ${usd(c.zero.spend)}`,
        );
      if (c.high.count)
        parts.push(
          `${num(c.high.count)} 组 ACOS 超过 ${num(goals.target_bp / 100)}%，花费 ${usd(c.high.spend)}`,
        );
      text = parts.join("。") + "。";
    } else if (!c.good.count) {
      title = "数据不足，暂缓调整";
      text = `${c.low.count} 组点击量未达门槛，${c.check.count} 组数据待查，${c.idle.count} 组没有花费。请先核实投放记录和归因窗口。`;
    }
    return `<section class="panel aa-review"><div class="aa-review-left">
      <div class="row wrap"><h2>${esc(title)}</h2>${pill("本机筛查", "blue")}</div>
      <p>${esc(text)}</p>
      <div class="actions">${aiAction(s)}${d.review.count ? link("analysis-filter", "查看需复核项 →", "review") : ""}</div>
      </div>${distribution(d)}</section>`;
  }
  function aiAction(s, row) {
    const index = row ? s.answer?.rows.indexOf(row) : -1;
    if (index >= 0) return btn("analysis-follow", "追问这组", "ai", "primary", index);
    if (!store.model) {
      if (offline || store.demo)
        return (
          (s.answer && !row
            ? btn("analysis-resume", "继续示例对话", "ai", "primary")
            : btn("analysis-example", "体验示例对话", "ai", "primary", row ? row.id : "")) +
          (s.answer && !row && (s.answer.memoryIds.length || R.adMemory.items.length)
            ? link("analysis-example", "重新体验解读")
            : "") +
          (offline
            ? link("analysis-connect", "如何启用 AI 解读")
            : link("analysis-settings", "连接 AI 模型"))
        );
      return btn("analysis-settings", "连接 AI 模型", "ai", "primary");
    }
    return btn(
      "analysis-ask",
      row ? "让 AI 分析这组" : s.answer ? "重新生成解读" : "生成 AI 解读",
      "ai",
      "primary",
      row ? row.id : "",
    );
  }
  function scopeWarning(s) {
    if (s.src.scope === "ledger" && R.covered < days)
      return "本期广告覆盖尚未全部核对，仅分析已录入记录。";
    if (s.src.meta && !s.src.meta.all_time && !s.src.meta.start)
      return "报表日期待核实，请先确认下载范围。";
    return "";
  }

  function guard(s, r) {
    const p = r.sku && s.products.get(r.sku);
    if (!p) return "先核对商品发布状态、可售库存和单件利润。";
    if (unpublished(p)) return "当前发布状态待查，先到 Seller Center 核实，暂缓放量。";
    if (p.stock === 0) return "当前库存快照为零，先核实可售数量，暂缓放量。";
    if (p.stale || p.stock == null) return "库存快照缺失或较旧，先更新可售数量。";
    if (urgent(p)) return "当前有断货风险，核对在途和到货时间后再决定是否放量。";
    return "核对当前单件利润和库存覆盖后，再考虑小幅测试。";
  }
  function advice(s, r) {
    const g = R.adGoals;
    switch (r.kind) {
      case "zero":
        return `${num(r.clicks)} 次点击花费 ${usd(r.spend)}，暂无归因销售。先等归因窗口结束，再核对搜索词相关性和详情页转化。`;
      case "high":
        return `按当前归因销售计算，花费高出目标约 ${usd(r.excess)}。先检查流量匹配和点击成本，确认归因后再测试小幅下调广告竞价。`;
      case "good":
        return `当前 ACOS 在目标内。${guard(s, r)}`;
      case "low":
        return `还差 ${num(g.min_clicks - r.clicks)} 次点击才达到筛查门槛。先观察并核对归因，不凭当前样本否词或加价。`;
      case "check":
        return "请检查分组标识、曝光与点击、订单和归因销售是否一致，暂缓调整。";
      default:
        return "本组暂无广告花费。请核对报表范围和投放状态。";
    }
  }
  const badge = (r) => pill(labels[r.kind][0], labels[r.kind][1]);
  function nameCell(name, r) {
    return `<button class="aa-name" data-action="analysis-detail" data-v="${r.id}" title="${esc(name + " · " + r.context)}"><b>${esc(name)}</b><small>${esc(r.context)}</small></button>`;
  }
  function worklist(s) {
    const data = s.data;
    const filters = [
      ["review", "需复核", (r) => r.review],
      ...Object.entries(labels).map(([k, [name]]) => [k, name, (r) => r.kind === k]),
      ["rest", "其他", (r) => ["check", "low", "idle"].includes(r.kind)],
    ];
    const cols = [
      [dims[s.dimension], (r) => r.title, nameCell],
      ["筛查结果", (r) => labels[r.kind][0], (_, r) => badge(r)],
      moneyCol("花费", "spend"),
      ["点击", (r) => r.clicks, num],
      moneyCol("CPC", "cpc"),
      moneyCol("归因销售", "attributed"),
      ["ACOS", (r) => r.acos, (v) => ratio(v, 1)],
      ["ROAS", (r) => r.roas, (v) => (v == null ? "—" : v.toFixed(2))],
      ["建议", (r) => labels[r.kind][2], (v, r) => link("analysis-detail", v + " →", r.id)],
    ];
    const count = `<strong>优化清单</strong>${pill(num(data.items.length) + " 组")}`;
    return `<div class="aa-list">${grid(data.items, cols, filters, count)}</div>`;
  }
  function detailDialog(s, r) {
    const names = ["SKU", "Item ID", "广告活动", "广告组", "投放词 / 分组", "搜索词", "匹配方式"];
    const info =
      s.dimension === "detail"
        ? r.key.map((v, i) => [names[i], v]).filter(([, v]) => v)
        : [
            [dims[s.dimension], r.title],
            ["合并明细", r.count + " 条"],
          ];
    const measurements = [
      ["广告花费", usd(r.spend)],
      ["归因销售", usd(r.attributed)],
      ["ACOS", ratio(r.spend, r.attributed)],
      ["点击量", num(r.clicks)],
      ["CPC", usd(r.cpc)],
      ["ROAS", r.roas == null ? "—" : r.roas.toFixed(2)],
      ...(r.impressions != null
        ? [
            ["曝光", num(r.impressions)],
            ["CTR", ratio(r.clicks, r.impressions)],
          ]
        : []),
      ...(r.orders != null
        ? [
            ["归因订单", num(r.orders)],
            ["点击转化率", ratio(r.orders, r.clicks)],
          ]
        : []),
    ];
    const reference =
      r.reference == null
        ? ""
        : `<div class="aa-ref"><small>达到目标 ACOS 的参考平均 CPC</small>
      <b>${usd(r.reference)}</b>
      <p>${usd(r.attributed)} × ${num(R.adGoals.target_bp / 100)}% ÷ ${num(r.clicks)} 次点击。假设归因销售与点击量不变。此值仅用于复盘，实际竞价还需按转化率和利润核算。</p></div>`;
    const matched = r.sku && s.products.has(r.sku);
    dialog(
      "投放诊断",
      `<div class="stack aa-details"><div class="row wrap">${badge(r)}<strong>${esc(s.src.label)}</strong></div>
      <small>${esc(scopeNote(s))}</small><div class="aa-fields">${info.map(([label, value]) => `<span>${label}</span><b>${esc(value)}</b>`).join("")}</div>
      <div class="facts">${measurements.map(([label, v]) => `<div><small>${label}</small><b>${v}</b></div>`).join("")}</div>
      ${hint(esc(advice(s, r)), r.review ? "amber" : "")}${reference}
      ${r.review && matched ? `<p>${esc(guard(s, r))}</p>` : ""}
      <div class="actions">${aiAction(s, r)}${matched ? btn("detail", "查看商品", "cube", "", r.sku) : ""}${btn("analysis-raw", "查看原报表", "ads")}</div></div>`,
      true,
    );
  }
  function empty(s) {
    return `<section class="panel first">${icon("chart", 38)}<h2>当前范围没有广告明细</h2>
      <p>可切换日期或选择已导入的整段汇总。首次使用可导入 Walmart Connect 的 Item Performance 或 Item Keyword Performance。</p>
      <div class="actions">${btn("analysis-import", "导入广告报表", "upload", "primary")}${btn("report-help", "下载说明", "info")}</div></section>`;
  }
  function view() {
    const s = current(),
      bar = sourceBar(s);
    if (s.error)
      return bar + hint(esc(s.error) + " " + link("analysis-retry", "重新读取"), "amber");
    if (!s.data) return bar + noData("正在读取所选报表…");
    if (!s.data.items.length) return bar + empty(s);
    const warn = scopeWarning(s);
    return (
      bar +
      `<div class="aa-caption"><span>${esc(scopeNote(s))}</span>${warn ? `<span class="aa-caution">${esc(warn)}</span>` : ""}</div>` +
      summary(s) +
      review(s) +
      answerBox(s) +
      worklist(s)
    );
  }
  function exportList(s) {
    const result = filtered();
    if (!result.length) throw Error("当前筛选下没有可导出的投放。");
    const headings = [
      "来源",
      "统计范围",
      "归因窗口",
      "数据说明",
      "分析维度",
      "分析对象",
      "所含明细数",
      "SKU",
      "Item ID",
      "广告活动",
      "广告组",
      "投放词或分组",
      "搜索词",
      "匹配方式",
      "目标 ACOS",
      "最低点击",
      "筛查结果",
      "花费 USD",
      "归因销售 USD",
      "点击",
      "CPC USD",
      "ACOS",
      "ROAS",
      "曝光",
      "归因订单",
      "参考平均 CPC USD",
      "建议",
    ];
    const dollars = (v) => (v == null ? "" : (v / 100).toFixed(2));
    const data = result.map((r) => {
      const ids =
        s.dimension === "detail"
          ? r.key
          : adMetrics.detailKeys.map((k) =>
              k === s.dimension ? r.key[0] : k === "item" && s.dimension === "sku" ? r.key[1] : "",
            );
      return [
        s.src.label,
        range(s),
        s.src.window,
        scopeNote(s),
        dims[s.dimension],
        r.title,
        r.count,
        ...ids,
        num(R.adGoals.target_bp / 100) + "%",
        R.adGoals.min_clicks,
        labels[r.kind][0],
        dollars(r.spend),
        dollars(r.attributed),
        r.clicks,
        dollars(r.cpc),
        r.acos == null ? "" : ratio(r.acos, 1),
        r.roas == null ? "" : r.roas.toFixed(2),
        r.impressions,
        r.orders,
        dollars(r.reference),
        advice(s, r),
      ];
    });
    download(
      `Harbor-${store.id}-广告分析-${s.dimension}-${range(s)}`,
      [headings, ...data].map((row) => csvRow(row, true)).join("\r\n"),
    );
  }

  function goalsDialog() {
    const g = R.adGoals;
    dialog(
      "广告分析目标",
      `<form id="analysis-goals" class="stack">
      <p>${esc(store.name)} · ${offline ? "只用于本次演示，刷新后恢复默认值。" : "仅保存到本机当前店铺，适用于广告分析页的所有报表。"}</p>
      ${field("目标 ACOS（%）", "target", g.target_bp / 100, "number", 'min="0.01" max="1000" step="0.01" required')}
      ${field("最低点击量（次）", "clicks", g.min_clicks, "number", 'min="1" max="1000000" step="1" required')}
      <small>可参考单件利润和可承受的推广费用设置目标。默认 30% 与 20 次点击仅供试用。调整目标不会修改实际广告。</small>
      ${submit(offline ? "应用到演示" : "保存目标")}</form>`,
    );
  }
  function help() {
    dialog(
      "广告分析口径",
      `<div class="stack aa-help">
      <div><h2>一次选择一份报表</h2><p>按日数据跟随报表日期。整段汇总始终按下载时的范围分析。不同报表和归因窗口分开计算，同一笔花费不会跨报表累加。</p></div>
      <div><h2>先按维度合计，再筛查</h2><p>投放明细按商品、活动、广告组、投放词、搜索词及匹配方式等已有字段分组。切换维度后，同一标识的记录会跨行合计，再按总金额计算 ACOS 和 ROAS。缺少某项数据时以横线显示。</p></div>
      <div><h2>需复核花费如何计算</h2><p>有花费且点击达到门槛的组里，将无归因销售和 ACOS 超过目标的组分开标记。需复核花费等于这两类的全部花费，实际可节省金额仍需验证。其他包含样本不足、无花费和数据待查。</p></div>
      <div><h2>ACOS 与点击成本</h2><p>ACOS = 花费 ÷ 归因销售额。ROAS = 归因销售额 ÷ 花费。CPC = 花费 ÷ 点击量。判断盈亏还需核对采购成本、佣金和 WFS 费用。先等归因窗口结束，再决定是否调整投放。</p></div>
      <div><h2>针对解读继续追问</h2><p>首次解读后，可引用回答或插入投放编号。筛选下方表格不会更换对话样本。每次追问都会带上首次解读和最近 3 轮问答。离开页面或更换分析范围前，请下载需要保留的对话。</p></div>
      <div><h2>让下次解读记住你的要求</h2><p>在对话中输入“记住：新品前 14 天先观察”，确认后保存。也可以从问答中选一句存入「本店记忆」。新分析会按适用范围自动选中，可在发送前取消。记忆不会自动修改目标 ACOS 或实际投放。</p></div>
      ${hint("本机筛查按设定条件计算。AI 解读只在你发起时调用已连接的模型。所有建议由你复核，工作台不会修改广告。")}
    </div>`,
      true,
    );
  }
  function connectInfo() {
    dialog(
      "启用 AI 广告分析",
      `<div class="stack"><p>离线演示可以筛查模拟广告、调整目标并导出结果。生成 AI 解读需要启动本地版。</p>
    <p>在「API 与 AI 设置」为当前店铺启用 ChatGPT 订阅、本机 Ollama、OpenAI API 或 DeepSeek。返回本页后，点击「生成 AI 解读」，即可在回答下方连续追问。</p>
      ${btn("analysis-settings", "查看模型设置", "connections", "primary")}</div>`,
    );
  }
  const { ref } = adChat;
  function answerBox(s) {
    const a = s.answer;
    if (!a) return "";
    return adChat.render(
      a,
      s.src.label + " · " + range(s) + " · " + dims[s.dimension],
      focusLabels[a.focus],
    );
  }
  function showAnswer(s, answer) {
    s.answer = answer;
    s.pending = null;
    modal.close();
    paint();
    $(".aa-reply").scrollIntoView({ block: "start" });
  }
  function example(s, row) {
    if ((!offline && !store.demo) || store.model) return;
    const rows = row
      ? [row]
      : filtered()
          .slice()
          .sort((a, b) => Number(b.review) - Number(a.review) || b.spend - a.spend)
          .slice(0, 12);
    if (!rows.length) throw Error("请先选择要分析的投放。");
    showAnswer(s, adChat.start(rows, "overview"));
  }
  function exportAnswer(s) {
    const a = s.answer;
    const lines = [
      "Harbor · AI 广告分析",
      store.name,
      s.src.label,
      scopeNote(s),
      `${dims[s.dimension]} · 目标 ACOS ${R.adGoals.target_bp / 100}% · 最低 ${R.adGoals.min_clicks} 次点击`,
      a.model + " · " + focusLabels[a.focus],
      ...a.turns.flatMap((t, i) => [
        "",
        ...(t.question ? ["我", t.question] : []),
        (a.request ? "AI" : "示例") + " · " + (i ? "回答 " + i : "首次解读"),
        t.answer,
      ]),
      "",
      "样本对照",
      ...a.rows.map(
        (r, i) =>
          `${ref(i)} ${r.title} · ${r.context} · 花费 ${usd(r.spend)} · 归因销售 ${usd(r.attributed)} · ${r.clicks} 次点击`,
      ),
      "解读仅供复核，未执行广告操作。",
    ];
    downloadFile(
      `Harbor-${store.id}-AI广告对话-${range(s)}.txt`,
      new Blob(["\ufeff", lines.join("\r\n")], { type: "text/plain;charset=utf-8;" }),
    );
  }
  function askDialog(s, row) {
    const m = store.model;
    if (!m) return connectInfo();
    const cloud = m.provider !== "ollama",
      provider = providers[m.provider];
    const chosen = row ? [row] : filtered();
    if (!chosen.length) throw Error("请先选择要分析的投放。");
    // Default to the largest spend in the current selection. Keep the order stable.
    const sample = chosen
      .slice()
      .sort((a, b) => b.spend - a.spend)
      .slice(0, 12);
    s.pending = sample;
    const share =
      s.src.meta &&
      ["itemKeyword", "keyword"].includes(s.src.level) &&
      ["detail", "term", "search"].includes(s.dimension);
    const info = row
      ? "选中的 1 组投放"
      : `当前筛选 ${num(chosen.length)} 组中花费最高的 ${sample.length} 组`;
    const defaultFocus = row?.review
      ? "cost"
      : ["term", "search"].includes(s.dimension)
        ? "terms"
        : "overview";
    dialog(
      "生成 AI 解读",
      `<form id="analysis-ask" class="stack" autocomplete="off">
      ${s.answer ? hint("生成成功后将替换当前对话。如需保留，请先返回下载对话。", "amber") : ""}
      <div class="row wrap"><strong>${esc(s.src.label)}</strong>${pill(provider + " · " + m.name, cloud ? "purple" : "blue")}</div>
      <small>${esc(scopeNote(s))} · ${dims[s.dimension]}</small>
      <details class="aa-preview"><summary>${info} · 查看样本</summary>
      ${sample.map((r, i) => `<p>${ref(i)} ${esc(r.title + " · " + r.context)}　${usd(r.spend)}</p>`).join("")}</details>
      ${select("分析重点", "focus", Object.entries(focusLabels), defaultFocus)}
      ${adMemory.preview(defaultFocus, m.provider)}
      ${field("补充问题（可选）", "question", "", "text", 'maxlength="300" placeholder="例如，哪些投放需要等归因窗口结束再判断？"')}
      <small>${cloud ? "将发送给 " + provider : "仅发送给本机 Ollama"}的数据包括原始问题、日期范围、归因窗口、分析目标、该来源合计和样本指标。默认用临时编号代替投放标识。请勿在问题中填写敏感信息。</small>
      ${share ? `<label class="check"><input name="share_terms" type="checkbox">附带所选维度的投放词、搜索词或匹配方式原文，用于分析词义</label>` : ""}
      ${cloud ? `<label class="check"><input name="confirm_cloud" type="checkbox" required>同意本次向 ${provider} 发送上述数据${R.adMemory.items.length ? "及勾选的记忆原文" : ""}，${m.provider === "codex" ? "并使用 Codex 用量" : "并承担可能的 API 费用"}</label>` : ""}
      ${submit(cloud ? "发送给 " + provider : "使用本机模型分析")}
    </form>`,
      true,
    );
    // Discard hidden drafts and sample labels when the first-question dialog closes.
    modal.addEventListener(
      "close",
      () => {
        if (!modal.open && $("#analysis-ask")) {
          modal.replaceChildren();
          s.pending = null;
        }
      },
      { once: true },
    );
  }
  async function submitForm(form) {
    const s = current(),
      f = new FormData(form);
    if (form.id.startsWith("analysis-memory-")) return adMemory.submitForm(s, form);
    if (form.id === "analysis-chat") {
      const command = adMemory.command(form.elements.question.value);
      if (command) return adMemory.editor(command[1], null, "command");
      const a = s.answer;
      return adChat.send(a, form, () => {
        if (!isCurrent(s) || s.answer !== a) return;
        $(".aa-reply").outerHTML = answerBox(s);
        for (const control of $$("#analysis-source, #analysis-dimension, #filter"))
          control.disabled = !!a.sending;
        adChat.focusLatest();
      });
    }
    if (form.id === "analysis-goals") {
      const goals = {
        target_bp: Math.round(Number(f.get("target")) * 100),
        min_clicks: Number(f.get("clicks")),
      };
      if (offline) {
        R.adGoals = offline.base.adGoals = goals;
        compute(s);
        modal.close();
        paint();
      } else {
        await api(path("ad-goals"), goals);
        modal.close();
        await load();
      }
      toast(offline ? "已应用到本次演示" : "已保存本店的广告分析目标");
      return;
    }
    if (form.id !== "analysis-ask" || !store.model || !s.pending)
      throw Error("请重新选择分析范围。");
    const m = store.model,
      rows = s.pending,
      focus = f.get("focus"),
      question = f.get("question").trim();
    const body = {
      days,
      end,
      revision: R.adRevision,
      scope: s.src.scope,
      level: s.src.level,
      window: s.src.window,
      report_id: s.src.meta?.id || 0,
      dimension: s.dimension,
      ...R.adGoals,
      focus,
      question,
      keys: rows.map((r) => r.key),
      provider: m.provider,
      name: m.name,
      binding: m.binding,
      confirm_cloud: f.has("confirm_cloud"),
      memory_ids: f.has("use_memories") ? adMemory.ids(focus, m.provider) : [],
      share_terms: f.has("share_terms"),
    };
    const confirmation = form.elements.confirm_cloud;
    if (confirmation) confirmation.checked = false;
    const reply = await api(path("ad-analysis"), body);
    if (!isCurrent(s)) return;
    if (!reply.conversation) throw Error("请重启最新版工作台后重新生成解读。");
    showAnswer(s, adChat.start(rows, focus, body, reply, providers[m.provider]));
  }

  async function act(k, v) {
    if (page !== "adAnalysis") return;
    const s = current();
    if (k.startsWith("analysis-memory")) return adMemory.act(s, k, v);
    switch (k) {
      case "analysis-goals":
        return goalsDialog();
      case "analysis-help":
        return help();
      case "analysis-connect":
        return connectInfo();
      case "analysis-retry":
        return load();
      case "analysis-import":
        go("ads");
        return reportFiles.act("report-ads");
      case "analysis-raw": {
        const m = s.src;
        go("ads");
        if (m.scope === "period") return adPeriods.open(m.meta.id);
        if (m.scope === "view") {
          tab = m.level + "|" + m.window;
          paint();
        }
        return;
      }
      case "analysis-settings":
        go("connections");
        $("#ai-connection")?.scrollIntoView({ block: "center" });
        return;
      case "analysis-filter":
        clearTable();
        filter = v;
        paint();
        $(".aa-list").scrollIntoView({ block: "start" });
        return;
      case "analysis-export":
        return exportList(s);
      case "analysis-detail":
        return detailDialog(s, s.data.items[+v]);
      case "analysis-ask":
        return askDialog(s, v === "" ? null : s.data.items[+v]);
      case "analysis-example":
        return example(s, v === "" ? null : s.data.items[+v]);
      case "analysis-resume":
        $(".aa-reply").scrollIntoView({ block: "start" });
        adChat.focusLatest();
        return;
      case "analysis-suggest":
        return adChat.suggest(+v);
      case "analysis-quote":
        return adChat.quote(s.answer, +v);
      case "analysis-follow":
        modal.close();
        return adChat.insert(ref(+v) + " ");
      case "analysis-clear":
        return dialog(
          "清空当前对话？",
          `<div class="stack"><p>首次解读和所有追问将从页面移除。需要保留时，请先下载对话。</p>
          <div class="actions">${btn("close", "取消")}${btn("analysis-text", "下载对话", "download")}${btn("analysis-clear-confirm", "确认清空", "", "primary")}</div></div>`,
        );
      case "analysis-clear-confirm":
        s.answer = s.pending = null;
        modal.close();
        paint();
        $(".aa-review").scrollIntoView({ block: "center" });
        return;
      case "analysis-text":
        return exportAnswer(s);
    }
  }
  document.addEventListener("input", ({ target }) => {
    if (target.id !== "analysis-question" || !state?.answer) return;
    state.answer.draft = target.value;
    $("#analysis-length").textContent = target.value.length + "/300";
  });
  document.addEventListener("change", ({ target: el }) => {
    if (
      page !== "adAnalysis" ||
      waiting ||
      !["analysis-source", "analysis-dimension"].includes(el.id)
    )
      return;
    const s = current();
    if (el.id === "analysis-source") {
      const src = s.choices.find((c) => c.key === el.value);
      if (!src) return;
      create(src, s.choices);
    } else {
      s.dimension = el.value;
      compute(s);
    }
    paint();
    document.getElementById(el.id)?.focus({ preventScroll: true });
  });
  return { clear, actions, view, act, submitForm, fromAds };
})();
