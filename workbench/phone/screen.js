"use strict";

// All user and store text is escaped here, including generated answers.
const phoneUI = (() => {
  const tabs = { home: "概览", daily: "销量", stock: "库存", ads: "广告", ai: "AI 问答" };
  const risks = {
    empty: ["无库存", "red"],
    urgent: ["断货风险", "red"],
    reorder: ["需补货", "orange"],
    excess: ["库存积压", "purple"],
    idle: ["无动销", "grey"],
    unknown: ["缺少库存", "grey"],
    normal: ["健康", "green"],
  };
  const queryHints = {
    ops: ["本期利润变化的主要原因是什么？", "库存有哪些风险需要优先处理？"],
    ads: ["哪些投放需要先复核？请按优先级说明。", "给我一周内可以验证的优化建议。"],
  };
  const names = { openai: "OpenAI", deepseek: "DeepSeek", ollama: "Ollama", codex: "ChatGPT 订阅" };
  const esc = (v) =>
    String(v ?? "").replace(
      /[&<>"']/g,
      (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch],
    );
  const fmt = (n, d = 0) =>
    n == null
      ? "—"
      : n.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  const usd = (c) => (c == null ? "—" : (c < 0 ? "−" : "") + "$" + fmt(Math.abs(c) / 100, 2));
  const pct = (n) => (n == null ? "—" : fmt(n * 100, 1) + "%");
  const short = (d) => (d ? d.slice(5).replace("-", "/") : "—");
  const period = (a, b) =>
    a === b ? a : a.slice(0, 4) === b.slice(0, 4) ? short(a) + " – " + short(b) : a + " – " + b;
  const shift = (d, n) =>
    new Date(Date.parse(d + "T00:00:00Z") + 86400000 * n).toISOString().slice(0, 10);
  const ctTime = (d) =>
    new Date(d).toLocaleTimeString("zh-CN", {
      timeZone: "America/Chicago",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
  const action = (k, label, cl = "", value = "", extra = "") =>
    `<button type="button" class="${cl}" data-do="${k}" data-v="${esc(value)}" ${extra}>${label}</button>`;
  const round = (k, i, title) => action(k, icon(i, 20), "circle", "", `aria-label="${title}"`);
  const chip = (title, color = "grey") => `<span class="chip ${color}">${esc(title)}</span>`;
  const risk = (p) => chip(...risks[p.risk]);
  const warning = (t) => `<div class="note">${icon("info", 16)}<span>${esc(t)}</span></div>`;
  const section = (text, more = "") => `<div class="row section"><h2>${text}</h2>${more}</div>`;
  const field = (title, v) =>
    `<div class="stat"><small>${title}</small><strong>${v}</strong></div>`;
  const empty = (title, text = "", key = "data") =>
    `<section class="card center empty">${icon(key, 30)}<h3>${esc(title)}</h3>${text ? `<p>${esc(text)}</p>` : ""}</section>`;
  const option = (value, title, selected) =>
    `<option value="${esc(value)}" ${selected ? "selected" : ""}>${esc(title)}</option>`;
  const search = (S, hint) =>
    `<label class="search">${icon("search")}<input id="search" aria-label="${hint}" placeholder="${hint}" value="${esc(S.search)}" type="search" maxlength="100"></label>`;
  const more = (S, len) =>
    len > S.limit
      ? action("more", `再显示 ${Math.min(len - S.limit, 30)} 条 ${icon("down", 16)}`, "more")
      : "";
  const match = (S, ...words) =>
    !S.search || words.join(" ").toLowerCase().includes(S.search.trim().toLowerCase());
  const guide = `<details class="guide"><summary>如何添加到手机主屏幕？</summary>
  <p><b>iPhone</b>　用 Safari 打开，点「分享 → 添加到主屏幕」。</p>
  <p><b>安卓</b>　用 Chrome 打开，点「⋮ → 添加到主屏幕」或「安装应用」。</p>
  <p>建议先添加，再从主屏幕图标打开并输入配对码。如果图标中仍提示绑定，请在电脑重新生成配对码。</p></details>`;

  function pairing(scanned, message = "") {
    return `<main class="welcome"><div class="brand">${logo} Harbor</div>
  <section class="card pair"><div class="pair-icon">${icon(scanned ? "shield" : "phone", 32)}</div>
  <h1>${scanned ? "确认绑定这台手机" : "连接电脑工作台"}</h1>
  <p>${scanned ? "请确认二维码来自你自己的电脑。绑定有效期为 30 天，会替换这个浏览器先前的授权。" : "请在电脑打开「管理 → 手机访问 → 绑定手机」，用相机扫码，或输入电脑上显示的 8 位配对码。"}</p>
  ${message ? warning(message) : ""}
  <form id="pair" class="stack">${scanned ? "" : `<input type="text" id="pin" aria-label="8 位配对码" inputmode="numeric" maxlength="8" pattern="[0-9]{8}" autocomplete="one-time-code" placeholder="00000000" required>`}
  <button class="primary">${scanned ? "确认绑定" : "绑定手机"}${icon("arrow")}</button></form>
  ${scanned ? action("cancel-pair", "取消扫码", "more") : ""}
  </section>${guide}<p class="foot">${icon("shield", 15)} 仅限同一 Tailscale 账号 · 默认只读</p></main>`;
  }
  function unavailable(message) {
    return `<main class="welcome"><div class="brand">${logo} Harbor</div>${empty("暂时无法连接电脑", message, "connections")}
 <p>请确认电脑已开机、未休眠，工作台的手机访问已开启，两台设备均已连接 Tailscale。</p>${action("retry", "重新连接", "primary")}</main>`;
  }
  function settings(S) {
    return `<div class="stack"><div class="item-head"><div class="pair-icon">${icon("phone", 24)}</div>
 <div><h3>${esc(S.session.label)}</h3><small>${S.session.stores.length} 家店铺 · ${esc(new Date(S.session.expires * 1000).toLocaleDateString("zh-CN"))} 到期</small></div></div>
 <p>本机通过 Tailscale 连接电脑。请保持电脑在线、工作台运行。关闭手机访问可暂停所有手机连接。</p>
 <p>手机仅可查看经营数据。AI 问答需在电脑上按店铺单独授权。配对凭证只保存在这个浏览器或主屏幕应用内。</p>
 ${guide}${action("unbind", "解绑此手机", "danger")}</div>`;
  }
  function rangeButton(S) {
    return action(
      "range",
      icon("calendar", 16) + period(S.R.start, S.R.end) + icon("down", 14),
      "range",
      "",
      'aria-label="选择报表日期"',
    );
  }
  function dateForm(S) {
    return `<form id="dates" class="stack"><div class="segments">${[7, 14, 30].map((n) => action("preset", "近 " + n + " 天", S.R.days === n && S.R.end === shift(S.R.today, -1) ? "selected" : "", n)).join("")}</div>
 <label>开始日期<input type="date" name="start" value="${S.R.start}" min="2000-01-01" max="${S.R.today}" required></label>
 <label>结束日期<input type="date" name="end" value="${S.R.end}" min="2000-01-01" max="${S.R.today}" required></label>
 <p>按美国中部日期选择 1 至 90 天。快捷日期截至昨天，今日销量与库存始终按当前数据展示。</p>
 <div id="date-error" role="alert"></div><button class="primary">应用日期</button></form>`;
  }
  function layout(S, body) {
    return `<header>${logo}<div class="shop"><div class="eyebrow">美国站 · WFS ${S.shop.demo ? chip("演示", "orange") : ""}</div>
 <div class="shop-name"><b>${esc(S.shop.name)}</b>${S.session.stores.length > 1 ? icon("down", 16) : ""}</div>
 ${S.session.stores.length > 1 ? `<select id="shops" aria-label="切换店铺">${S.session.stores.map((s) => option(s.id, s.name + (s.demo ? " · 演示" : ""), s.id === S.shop.id)).join("")}</select>` : ""}</div>
 ${round("refresh", "sync", "刷新数据")}${round("settings", "phone", "本机设置")}</header>
 <main id="content">${body}</main>
 <nav aria-label="手机工作台">${Object.entries(tabs)
   .map(([k, v]) =>
     action(
       "tab",
       icon(k, 21) + v,
       k === S.tab ? "selected" : "",
       k,
       k === S.tab ? 'aria-current="page"' : "",
     ),
   )
   .join("")}</nav>`;
  }

  // Missing dates leave gaps, including in the compact chart.
  function spark(M) {
    const values = M.units.slice().reverse(),
      top = Math.max(1, ...values);
    let path = "",
      dots = "",
      open = false;
    values.forEach((v, i) => {
      if (v == null) {
        open = false;
        return;
      }
      const x = 5 + i * 9,
        y = 54 - (45 * v) / top;
      path += (open ? " L" : " M") + x + " " + y;
      dots += `<circle cx="${x}" cy="${y}" r="${i === 15 ? 3.7 : 1.8}" fill="${i === 15 ? "white" : "#77f2e5"}"/>`;
      open = true;
    });
    return `<svg viewBox="0 0 146 63" class="spark" role="img" aria-label="最近 16 天销量趋势，空缺处无数据"><path d="M5 10h135M5 32h135M5 54h135" stroke="white" stroke-opacity=".18" stroke-dasharray="3 3" fill="none"/><path stroke="#77f2e5" stroke-width="2.3" stroke-linejoin="round" fill="none" d="${path}"/>${dots}</svg>`;
  }
  function source(S) {
    const m = S.matrix,
      at = m.meta[0]?.at;
    if (S.fetching && m.source === "api")
      return S.fetching === "history" ? "正在补全前 15 天…" : "Marketplace · 读取中…";
    if (S.fetching) return "本地订单 · 正在读取 API…";
    if (m.source === "demo") return "演示数据 · 静态样本";
    return (
      (m.source === "api" ? "Marketplace" : "本地订单") +
      (at ? " · " + ctTime(at) + " CT" : m.units[0] == null ? " · 今日暂无数据" : "")
    );
  }
  function liveCard(S) {
    const m = S.matrix;
    return `<div class="hero"><div class="row"><h2>今日销量 <span>件</span></h2><span>${short(m.dates[0])} · 美国中部</span></div>
 <div class="row"><div class="today"><b>${fmt(m.units[0])}</b><span>昨日　${fmt(m.units[1])} 件</span></div>${spark(m)}</div>
 <div class="row hero-bottom"><span class="source">${source(S)}</span>${S.tab === "home" ? action("tab", "查看明细" + icon("right", 16), "", "daily") : S.shop.live ? action("source", m.source === "api" ? "看本地订单" : "看 API 销量", "", "") : ""}</div></div>
 ${S.liveWarning ? warning(S.liveWarning) : ""}`;
  }
  function delta(v, b) {
    if (v == null || b == null || !b) return "<small>上期无可比值</small>";
    const change = (v - b) / Math.abs(b);
    return `<small>较上期 <span class="${change > 0 ? "pos" : change < 0 ? "neg" : ""}">${change > 0 ? "+" : ""}${pct(change)}</span></small>`;
  }
  function home(S) {
    const r = S.R,
      t = r.total,
      p = r.products,
      missing = [];
    if (t.missing) missing.push("存在未匹配成本的销量");
    if (r.covered !== r.days) missing.push(`广告已核对 ${r.covered}/${r.days} 天`);
    const attention = p.filter((x) => ["empty", "urgent", "reorder"].includes(x.risk));
    const data = [
      ["sales", "销售额", usd],
      ["profit", "预估利润", usd],
      ["orders", "订单数", fmt],
      ["units", "销量", fmt],
      ["pre", "广告前利润", usd],
      ["spend", "已记广告费", usd],
    ];
    return `<div id="live">${liveCard(S)}</div>
 ${section("经营表现", rangeButton(S))}
 <section class="card"><div class="metrics">${data.map(([k, title, format]) => `<div class="stat"><small>${title}</small><strong>${format(t[k])}</strong>${delta(t[k], r.before[k])}</div>`).join("")}</div>
 <div class="footline">电脑账本 · ${r.days} 天 · 美元 · ${r.end === r.today ? "含今天，可能不完整" : "截至 " + r.end}</div>
 ${missing.length ? warning(missing.join("，") + "。暂不计算完整利润。") : ""}</section>
 ${attention.length ? action("attention", `<span class="alert-icon">${icon("stock", 20)}</span><span>有 <b>${attention.length}</b> 个 SKU 需关注库存</span>${icon("right")}`, "attention") : ""}
 ${section("销售额排行", `<small>选定周期 · 前 5 名</small>`)}
 ${
   p.some((x) => x.stats.sales > 0)
     ? `<section class="card ranking">${p
         .filter((x) => x.stats.sales > 0)
         .slice(0, 5)
         .map(
           (x, i) =>
             `<div class="rank"><span>${i + 1}</span><div><b>${esc(x.title || x.sku)}</b><small>${esc(x.sku)}</small></div><div><strong>${usd(x.stats.sales)}</strong><small>利润 ${usd(x.stats.profit)}</small></div></div>`,
         )
         .join("")}</section>`
     : empty("本期暂无已入账销售", "在电脑上同步或导入订单后刷新。", "orders")
 }
 ${action("ops", "用 AI 解读本期经营表现" + icon("ai"), "more")}`;
  }

  function daily(S) {
    return `<div id="live">${liveCard(S)}</div>
 ${section("逐日销量", `<small>今天 + 前 15 天 · 左右滑动</small>`)}
 ${S.shop.live && S.api ? `<div class="row micro"><small>今日约 5 分钟刷新</small>${action("history", icon("sync", 16) + (S.fetching ? "读取中…" : "更新前 15 天"), "link", "", S.fetching ? "disabled" : "")}</div>` : ""}
 ${search(S, "搜索父体、子体 SKU 或商品名")}
 <div id="list">${dailyRows(S)}</div>
 <p class="explain">点父体展开子体，点 SKU 查看完整记录。${S.api ? "历史快照 30 分钟内复用。" : ""}合计为全店销量。「—」表示暂无数据，0 表示当日已记录且未售出。</p>
 ${S.shop.live ? "" : S.shop.demo ? "" : warning("正在查看电脑本地订单。需要实时销量时，请在电脑端连接 Marketplace API。")}`;
  }
  function dailyRows(S) {
    const m = S.matrix;
    const groups = m.groups
      .map((g, i) => [g, i])
      .filter(
        ([g]) => match(S, g.sku, g.title) || g.children.some((c) => match(S, c.sku, c.title)),
      );
    if (!groups.length)
      return empty(
        S.search ? "没有匹配的商品" : "暂无商品",
        S.search ? "请更换关键词。" : "请先在电脑上导入商品，或同步订单。",
        "cube",
      );
    function numbers(a) {
      return a.map((v) => `<td>${fmt(v)}</td>`).join("");
    }
    function line(g, i, childIndex = -1) {
      const child = childIndex >= 0;
      const parent = g.children?.length,
        expanded = parent && (S.search.trim() ? !S.folded.has(g.sku) : S.open.has(g.sku));
      const label = `<span class="product"><b>${esc(g.sku)}</b><small>${esc(g.title || g.sku)}</small></span>`;
      return (
        `<tr class="${child ? "child" : parent ? "parent" : "single"}"><th scope="row">${parent ? action("group", icon(expanded ? "down" : "right", 16) + label + `<em>${g.children.length}</em>`, "group", i, `aria-expanded="${!!expanded}"`) : action("sku", (child ? '<i aria-hidden="true"></i>' : "") + label, "group", i + "." + childIndex)}</th>${numbers(g.units)}</tr>` +
        (expanded ? g.children.map((c, j) => line(c, i, j)).join("") : "")
      );
    }
    return `<div class="table card" tabindex="0" aria-label="按商品查看 16 天销量"><table>
 <thead><tr><th scope="col">商品 / SKU</th>${m.dates.map((d, i) => `<th scope="col">${i === 0 ? "今天" : i === 1 ? "昨天" : short(d)}</th>`).join("")}</tr></thead>
 <tbody><tr class="sum"><th scope="row">全店合计</th>${numbers(m.units)}</tr>
 ${groups
   .slice(0, S.limit)
   .map(([g, i]) => line(g, i))
   .join("")}</tbody></table></div>${more(S, groups.length)}`;
  }
  function sku(S, value) {
    const [i, j] = value.split(".").map(Number);
    const parent = S.matrix.groups[i];
    const product = j >= 0 ? parent.children[j] : parent;
    const item = S.R.products.find((p) => p.sku === product.sku);
    const total = (n) => {
      const days = product.units.slice(1, n + 1);
      return days.some((v) => v == null) ? null : days.reduce((v, x) => v + x, 0);
    };
    return `<div class="stack sku-record">
   <div><h3>${esc(product.title)}</h3><p>${esc(product.sku)}</p>${j >= 0 ? `<small>所属父体　${esc(parent.sku)} · ${esc(parent.title)}</small>` : ""}</div>
   <div class="grid three">${field("今日销量", fmt(product.units[0]))}${field("前 7 天", fmt(total(7)))}${field("前 15 天", fmt(total(15)))}</div>
   <small>截至昨天的完整日合计，缺少记录时显示「—」。</small>
   ${item ? `<div class="grid three">${field("可售库存", fmt(item.stock))}${field("建议补货", fmt(item.buy))}${field("库存状态", risk(item))}</div>` : ""}
   <div class="sku-dates">${S.matrix.dates.map((d, index) => `<div class="row"><span>${d}</span><b>${fmt(product.units[index])} 件</b></div>`).join("")}</div>
   </div>`;
  }
  const needs = (p) => ["empty", "urgent", "reorder"].includes(p.risk);
  function stock(S) {
    const p = S.R.products;
    return `${section("库存与补货", chip("近 30 天日均", "blue"))}
 <section class="card grid three">
 ${field("在库 SKU", fmt(p.filter((x) => x.stock > 0).length))}${field("需关注", fmt(p.filter(needs).length))}${field("缺少库存", fmt(p.filter((x) => x.stock == null).length))}</section>
 ${S.R.shortHistory ? warning("订单不足 30 天，日均销量与补货建议可能偏低。") : ""}
 <div class="filters">${search(S, "搜索 SKU 或商品名")}
 <select id="stock-filter" aria-label="按库存状态筛选">${Object.entries({
   all: ["全部"],
   attention: ["需关注"],
   ...risks,
 })
   .map(([k, [t]]) => option(k, t, S.risk === k))
   .join("")}</select></div>
 <div id="list">${stockRows(S)}</div>
 <p class="explain">库存来自电脑最近一次导入或同步。日均销量按最近 30 个完整美国中部自然日计算，补货建议已考虑符合到货日期的在途量。</p>`;
  }
  function stockRows(S) {
    const order = Object.keys(risks);
    const p = S.R.products
      .filter(
        (x) =>
          (S.risk === "all" || (S.risk === "attention" ? needs(x) : x.risk === S.risk)) &&
          match(S, x.sku, x.title),
      )
      .sort(
        (a, b) =>
          order.indexOf(a.risk) - order.indexOf(b.risk) ||
          (a.cover ?? Infinity) - (b.cover ?? Infinity),
      );
    if (!p.length) return empty("暂无符合条件的商品", "调整筛选条件或在电脑端更新库存。", "stock");
    return `<div class="stack">${p
      .slice(0, S.limit)
      .map(
        (x) => `<details class="card inventory">
 <summary><div class="row start"><div class="product"><b>${esc(x.title || x.sku)}</b><small>${esc(x.sku)}</small></div>${risk(x)}</div>
 <div class="grid three">${field("可售库存", fmt(x.stock))}${field("可售天数", fmt(x.cover, 1))}${field("建议补货", fmt(x.buy))}</div>
 <div class="row detail-toggle"><small>库存日期 ${esc(x.asof || "未知")} ${x.stale ? chip("需更新", "orange") : ""}</small>${icon("down", 16)}</div></summary>
 <div class="grid three extra">${field("日均销量", fmt(x.daily, 2))}${field("在途", fmt(x.inbound))}${field("预计售罄", short(x.need))}</div>
 <div class="grid three extra">${field("周期销量", fmt(x.stats.units))}${field("销售额", usd(x.stats.sales))}${field("预估利润", usd(x.stats.profit))}</div><small>报表周期 ${period(S.R.start, S.R.end)}</small>
 </details>`,
      )
      .join("")}</div>${more(S, p.length)}`;
  }

  const adPeriod = (s) =>
    s.all_time
      ? "所有时间"
      : s.scope === "period"
        ? s.start + " – " + s.end
        : period(s.start, s.end);
  const adTitle = (s) =>
    `${s.title} · ${s.window && s.window !== "未注明" ? s.window : "归因窗口未注明"} · ${adPeriod(s)}${s.scope === "period" ? " · 独立报表" : ""}`;
  function ads(S) {
    const s = S.A?.sources[S.index],
      analysis = S.analysis;
    const heading = section("广告分析", rangeButton(S));
    if (!s)
      return (
        heading + empty("当前没有可用的广告报表", "可调整报表日期，或在电脑端导入广告数据。", "ads")
      );
    const controls = `<section class="card report"><label>报表来源<select id="sources" aria-label="选择广告报表">${S.A.sources.map((r, i) => option(i, adTitle(r), S.index === i)).join("")}</select></label>
 <div class="row"><small>归因窗口 · ${esc(s.window || "报表默认")}</small>${chip(s.scope === "period" ? "独立报表" : "随日期更新", "blue")}</div>
 ${s.scope === "period" ? `<p>本表按原文件整体分析，不随顶部日期变化。</p>` : ""}</section>`;
    if (!analysis?.items.length) return heading + controls + empty("该来源暂无明细");
    const t = analysis.total,
      g = S.A.goals;
    return `${heading}${controls}
 <section class="card"><div class="metrics compact">${field("广告花费", usd(t.spend))}${field("归因销售额", usd(t.attributed))}${field("ACOS", pct(t.acos))}${field("ROAS", fmt(t.roas, 2))}</div>
 <div class="footline">${fmt(t.clicks)} 次点击 · CPC ${usd(t.cpc)} · 目标 ACOS ${pct(g.target_bp / 10000)}</div></section>
 <div class="row section"><h2>投放诊断</h2><select class="mini" id="dimension" aria-label="分析维度">${adMetrics
   .dimensions(s.rows)
   .map((d) => option(d, adMetrics.dims[d], d === S.dimension))
   .join("")}</select></div>
 <div class="review"><div>${icon("ai", 22)}<span>需复核 <b>${fmt(analysis.review.count)}</b> 组<small>花费 ${usd(analysis.review.spend)}</small></span></div>${action("ad-chat", "AI 解读" + icon("right", 16), "primary")}</div>
 <small>按 ${fmt(g.min_clicks)} 次点击门槛，优先展示高点击无归因及 ACOS 超标项。</small>
 ${search(S, "搜索当前维度的投放")}
 <div id="list">${adRows(S)}</div>`;
  }
  function adRows(S) {
    const items = S.analysis.items.filter((r) => match(S, r.title, r.context));
    if (!items.length) return empty("没有匹配的投放");
    return `<div class="stack">${items
      .slice(0, S.limit)
      .map((r) => {
        const [name, color, tip] = adMetrics.labels[r.kind];
        return `<details class="card ad-row">
   <summary><div class="row start"><div class="product"><b>${esc(r.title)}</b><small>${esc(r.context)}</small></div>${chip(name, color)}</div>
   <div class="grid three">${field("花费", usd(r.spend))}${field("归因销售", usd(r.attributed))}${field("ACOS", pct(r.acos))}</div>
   <div class="row detail-toggle"><small>${fmt(r.clicks)} 次点击 · ${tip}</small>${icon("down", 16)}</div></summary>
   <div class="grid three extra">${field("CPC", usd(r.cpc))}${field("ROAS", fmt(r.roas, 2))}${field("参考 CPC", usd(r.reference))}</div>
   <div class="grid three extra">${field("曝光", fmt(r.impressions))}${field("归因订单", fmt(r.orders))}${field("点击率", pct(r.ctr))}</div>
   ${action("ad-chat", "针对这组提问" + icon("ai", 16), "more", r.id)}
   </details>`;
      })
      .join("")}</div>${more(S, items.length)}`;
  }

  const modelName = (m) => `${names[m.provider] || m.provider} · ${m.name}`;
  function ai(S) {
    const ad = S.mode === "ads",
      m = S.R.model;
    const header =
      section(
        "AI 问答",
        S.thread ? action("new", "新对话" + icon("plus", 16), "link") : rangeButton(S),
      ) +
      `<div class="segments">${["ops", "ads"].map((v) => action("mode", v === "ops" ? "经营简报" : "广告分析", S.mode === v ? "selected" : "", v)).join("")}</div>`;
    if (!m)
      return (
        header +
        `<div class="card center empty">${icon("shield", 32)}<h3>本店暂未授权 AI</h3>
 <p>在电脑切换到本店，打开「管理 → 手机访问」，在这台手机旁选择「授权本店 AI」，再刷新这里。</p>
 ${action("refresh", "重新检查", "primary")}</div>`
      );
    if (ad && !S.samples.length)
      return (
        header +
        empty("请先选择广告数据", "在广告页选择一份报表与维度，再点「AI 解读」。", "ads") +
        action("tab", "前往广告页", "primary", "ads")
      );
    const source = ad ? S.A.sources[S.index] : null;
    const context = ad
      ? `<p>${esc(adTitle(source))} · ${adMetrics.dims[S.dimension]}</p>
 <details class="guide"><summary>查看 ${S.samples.length} 组分析样本</summary>
 ${S.samples.map((r, i) => `<p><b>[A${String(i + 1).padStart(2, "0")}]</b> ${esc(r.title)} · ${esc(r.context)} · 花费 ${usd(r.spend)}</p>`).join("")}</details>
 ${
   S.A.memory.length
     ? `<details class="guide"><summary>本店广告记忆 · ${S.memories.size} 条已选</summary>
 ${S.A.memory.map((r) => `<label class="check"><input type="checkbox" name="memory" value="${esc(r.id)}" ${S.memories.has(r.id) ? "checked" : ""} ${S.thread ? "disabled" : ""}><span>${esc(r.text)}${r.local_only ? " （仅本机）" : ""}</span></label>`).join("")}</details>`
     : ""
 }`
      : `<p>${S.R.start} 至 ${S.R.end} · 本期和上期账本汇总、当前库存风险分布。未入账的实时销量不参与分析。</p>`;
    return `${header}<section class="card context"><div class="row start"><strong>${icon("ai", 16)} ${esc(modelName(m))}</strong>${chip(m.provider === "ollama" ? "本机" : "云端", "blue")}</div>${context}</section>
 <div class="thread">${(S.thread?.turns || []).map((t) => `<div class="question">${esc(t.question)}</div><div class="answer">${esc(t.answer)}</div>`).join("")}</div>
 ${S.thread ? "" : `<div class="hints">${queryHints[S.mode].map((t, i) => action("hint", esc(t), "", i)).join("")}</div>`}
 <form class="card compose" id="ask"><textarea id="question" rows="3" placeholder="${S.thread ? "继续追问…" : "输入想了解的问题…"}" aria-label="向 AI 提问" maxlength="300" required>${esc(S.draft)}</textarea>
 <div class="row"><small>请勿输入个人信息或密钥</small><button class="primary">${S.thread ? "追问" : "发送"} ${icon("arrow", 16)}</button></div></form>
 <p class="explain">AI 建议需自行核实，无法修改店铺或投放。对话保留首轮和最近 3 轮。切换分析对象、刷新或离开本页面会清除对话。</p>`;
  }
  function disclosure(S) {
    const model = S.R.model;
    return `<div class="stack"><p>将向 <b>${esc(modelName(model))}</b> 发送你的问题、已有对话和${S.mode === "ads" ? `本次报表汇总、${S.samples.length} 组编号样本的指标及 ${S.memories.size} 条勾选的记忆。不会自动附带 SKU、广告名或关键词原文。` : "本期及上期经营汇总、日期和当前库存风险分布。"}</p>
 <p>${model.provider === "codex" ? "本次使用电脑已登录的 ChatGPT 订阅额度。" : "本次调用可能产生 API 费用。"}</p>
 ${action("send", "确认本次发送", "primary")}${action("close", "取消", "more")}</div>`;
  }
  function render(S) {
    return layout(S, { home, daily, stock, ads, ai }[S.tab](S));
  }
  function list(S) {
    return { daily: dailyRows, stock: stockRows, ads: adRows }[S.tab](S);
  }
  return {
    esc,
    shift,
    action,
    round,
    warning,
    empty,
    layout,
    guide,
    pairing,
    unavailable,
    settings,
    dateForm,
    queryHints,
    render,
    list,
    liveCard,
    sku,
    disclosure,
  };
})();
