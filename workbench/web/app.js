"use strict";
const $ = (s) => document.querySelector(s),
  $$ = (s) => Array.from(document.querySelectorAll(s));
const root = $("#app"),
  modal = $("#modal"),
  offline = window.SAMPLE;
const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[m],
  );
const num = (v) => (v == null ? "—" : v.toLocaleString("en-US", { maximumFractionDigits: 2 }));
const usd = (v, dec = 2) =>
  v == null
    ? "—"
    : (v / 100).toLocaleString("en-US", {
        style: "currency",
        currency: "USD",
        minimumFractionDigits: dec,
        maximumFractionDigits: dec,
      });
const ratio = (a, b) => (!b || a == null ? "—" : ((a / b) * 100).toFixed(1) + "%");
const dateOff = (day, n) => new Date(Date.parse(day) + 86400000 * n).toISOString().slice(0, 10);
const dateText = (d) => d?.slice(5).replace("-", "/");
const localTime = (d) =>
  new Date(d).toLocaleString("zh-CN", { timeZone: "America/Chicago", hour12: false });
const role = { admin: "管理员", operator: "运营", viewer: "只读" };
const risks = {
  empty: ["缺货", "red"],
  urgent: ["断货风险", "red"],
  reorder: ["需补货", "orange"],
  normal: ["健康", "green"],
  idle: ["无动销", "grey"],
  unknown: ["缺少库存", "grey"],
  excess: ["积压", "purple"],
};
const taskNames = { open: "待处理", doing: "跟进中", done: "已完成" };
const sections = [
  [
    "经营分析",
    [
      ["home", "经营概览"],
      ["daily", "销量日报"],
      ["cube", "商品与利润"],
      ["stock", "WFS 补货"],
      ["orders", "订单与退货"],
      ["ads", "广告表现"],
      ["target", "竞品与 Listing"],
    ],
  ],
  [
    "运营协作",
    [
      ["ai", "运营简报"],
      ["task", "团队任务"],
    ],
  ],
  [
    "管理",
    [
      ["connections", "API 与 AI 设置"],
      ["data", "数据中心"],
      ["users", "团队权限"],
    ],
  ],
];
const titles = Object.fromEntries(sections.flatMap((g) => g[1]));
let session,
  store,
  R,
  page = "home",
  days = 14,
  end,
  metric = "sales",
  filter = "",
  term = "",
  pageNo = 0,
  orderBy = "",
  desc = true,
  stamp = 0;
let list = [],
  columns = [],
  tab = "",
  notice,
  kind = "products",
  waiting = false,
  preview = null,
  modelAnswer = "";
const isAdmin = () => session.user.role === "admin",
  canWrite = () => session.user.role !== "viewer";
const pill = (text, color = "grey") => `<span class="pill ${color}">${esc(text)}</span>`;
const btn = (action, label, ic = "", cl = "", v = "") =>
  `<button type="button" class="${cl}" data-action="${action}" data-v="${esc(v)}">${ic ? icon(ic, 16) : ""}${esc(label)}</button>`;
const bare = (action, label, ic, v = "") =>
  `<button type="button" class="bare" data-action="${action}" data-v="${esc(v)}" aria-label="${esc(label)}" title="${esc(label)}">${icon(ic, 19)}</button>`;
const link = (action, label, v = "") => btn(action, label, "", "link", v);
const field = (label, name, val = "", type = "text", attrs = "") =>
  `<label>${esc(label)}<input type="${type}" name="${name}" value="${esc(val)}" ${attrs}></label>`;
const opts = (values, value) =>
  values
    .map(
      ([k, v]) =>
        `<option value="${esc(k)}" ${String(value) === String(k) ? "selected" : ""}>${esc(v)}</option>`,
    )
    .join("");
const select = (label, name, choices, value) =>
  `<label>${esc(label)}<select name="${name}">${opts(choices, value)}</select></label>`;
const submit = (label) => `<button class="primary" type="submit">${label}${icon("arrow", 16)}</button>`;
const hint = (msg, color = "") =>
  `<div class="hint ${color}">${icon("info", 17)}<span>${msg}</span></div>`;
const noData = (s = "此范围暂无数据") => `<div class="empty">${icon("data", 24)}${esc(s)}</div>`;
function toast(msg, bad = false) {
  clearTimeout(notice);
  let t = $("#toast");
  t.textContent = msg;
  t.className = bad ? "show error" : "show";
  notice = setTimeout(() => (t.className = ""), bad ? 6500 : 2800);
}
function problem(err) {
  const box = modal.open ? $("#modal .errorbox") : $(".auth .errorbox");
  if (box) {
    box.textContent = err.message;
    box.scrollIntoView({ block: "nearest" });
  } else toast(err.message, true);
}
function dialog(title, content, wide = false) {
  modal.setAttribute("aria-label", title);
  modal.className = wide ? "wide" : "";
  modal.innerHTML = `<header><h2>${esc(title)}</h2>${bare("close", "关闭", "close")}</header><div class="dbody">${content}<div class="errorbox" role="alert"></div></div>`;
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
}
async function api(path, body, streamSignal) {
  if (offline) throw Error("这是独立演示文件，请启动本地版使用写入、登录及同步功能。");
  const r = await fetch(
    "/api/" + path,
    body === undefined
      ? {}
      : {
          method: "POST",
          signal: streamSignal,
          headers: { "Content-Type": "application/json", "X-Harbor": "1" },
          body: JSON.stringify(body),
        },
  );
  if (r.status === 401) {
    modal.close();
    auth(false);
    throw Error("会话已过期，请登录");
  }
  if (!r.ok) {
    let m = await r.json().catch(() => ({}));
    throw Error(m.detail || "请求失败，请稍后重试");
  }
  return streamSignal ? r : r.json();
}
const path = (s) => store.id + "/" + s;
const brand = `<div class="logo">${logo}<strong>Harbor</strong></div>`;
function auth(setup) {
  reportFiles.reset();
  if (session?.user) storeSelection(null);
  salesBoard.clear();
  root.classList.remove("menu", "loading");
  ++stamp;
  R = null;
  session = null;
  store = null;
  list = [];
  preview = null;
  modelAnswer = "";
  root.innerHTML = `<main class="auth"><section class="welcome">${brand}<div><small>WALMART &nbsp; / &nbsp; UNITED STATES</small><h1>让经营数据<br>落到每个 SKU 上。</h1><p>销售与利润 &nbsp; / &nbsp; WFS 补货 &nbsp; / &nbsp; 广告分析</p></div>
 <svg viewBox="0 0 600 240" fill="none" aria-hidden="true">${Array.from({ length: 17 }, (_, i) => `<path d="M-40 ${200 + i * 5} C140 ${260 - i * 10} 260 ${60 + i * 10} 390 ${130 - i * 4} S560 ${120 - i * 11} 660 ${40 + i * 10}" stroke="#8ad6ff" opacity="${0.12 + 0.03 * i}"/>`).join("")}</svg><span>本地工作台 &nbsp; · &nbsp; 数据保存在运行电脑上</span></section>
 <div class="authright"><form id="${setup ? "setup" : "login"}" class="stack">
 <div>${pill("Walmart US", "blue")}<h1>${setup ? "创建管理员账号" : "欢迎回来"}</h1><p>${setup ? "初次运行，先设置本机登录信息。" : "登录 Harbor 运营工作台"}</p></div>
 ${field("账号", "name", "", "text", 'required maxlength="36" autocomplete="username"')}
 ${field(setup ? "密码 · 至少 10 个字符" : "密码", "password", "", "password", 'required maxlength="256" minlength="10" autocomplete="' + (setup ? "new" : "current") + '-password"')}
 ${setup ? `<label class="check"><input type="checkbox" name="demo" checked>先体验 64 个模拟 SKU（可另建真实店铺）</label><div id="first" hidden>${field("首家店铺名称", "store", "", "text", 'maxlength="48"')}</div>` : ""}
 ${submit(setup ? "进入工作台" : "登录")}<div class="errorbox" role="alert"></div></form></div></main>`;
}
function reset() {
  reportFiles.reset();
  filter = "";
  term = "";
  pageNo = 0;
  orderBy = "";
  desc = true;
  tab = "";
  metric = "sales";
  modelAnswer = "";
  preview = null;
}
// Remember only the selected shop ID in this tab. Access still comes from /session.
function storeSelection(id) {
  if (offline) return;
  try {
    const key = "harbor.shop." + session.user.id;
    if (id === undefined) return Number(sessionStorage.getItem(key));
    if (id === null) sessionStorage.removeItem(key);
    else sessionStorage.setItem(key, String(id));
  } catch {
    // Browser storage may be disabled. The store chooser still works in memory.
  }
}
async function boot(sid) {
  const my = ++stamp;
  const sess = offline ? await offline.open() : await api("session");
  if (my !== stamp) return;
  if (!sess.user) return auth(sess.setup);
  session = sess;
  sid ??= storeSelection();
  store = session.stores.find((s) => s.id === sid) || session.stores[0];
  end = end || dateOff(session.today, -1);
  if (!store) {
    root.innerHTML = noData("没有获授权的店铺，请联系管理员") + btn("logout", "退出");
    return;
  }
  await load();
}
async function load(range) {
  const my = ++stamp;
  const query = range || { days, end };
  root.classList.add("loading");
  try {
    const data = offline
      ? offline.report(query.days, query.end)
      : await api(path(`report?days=${query.days}&end=${query.end}`));
    if (my !== stamp) return;
    if (range) {
      modal.close();
      pageNo = 0;
    }
    modelAnswer = "";
    R = data;
    storeSelection(store.id);
    session.today = data.matrix.dates[0];
    days = data.days;
    end = data.end;
    paint();
  } catch (e) {
    if (my === stamp && !range) {
      root.innerHTML = noData(e.message) + btn("retry", "重试", "sync");
    }
    throw e;
  } finally {
    if (my === stamp) root.classList.remove("loading");
  }
}
function paint() {
  root.classList.remove("menu");
  if (!R) return;
  const active = R.tasks.filter((t) => t.state !== "done").length;
  const rail = sections
    .map(
      ([title, items]) =>
        `<div class="group">${title}</div>${items
          .filter(([k]) => !["users", "connections"].includes(k) || isAdmin())
          .map(
            ([k, t]) =>
              `<button data-action="nav" data-v="${k}" class="nav ${page === k ? "active" : ""}">${icon(k)}${t}${k === "task" && active ? `<b>${active}</b>` : ""}</button>`,
          )
          .join("")}`,
    )
    .join("");
  root.innerHTML = `<div class="shade" data-action="menu"></div><aside>${brand}${rail}<div class="railbottom">
 <div class="local"><i></i>${offline ? "离线演示文件" : "本机运行"}<small>USD &nbsp; / &nbsp; 美国中部时间</small></div>
 </div></aside><main class="shell"><div class="top">
 ${bare("menu", "导航", "bars")}
 <div class="switch">${icon("shop", 19)}<strong>${esc(store.name)}</strong>${icon("down", 14)}<select id="stores" aria-label="切换店铺">${opts(
   session.stores.map((s) => [s.id, s.name]),
   store.id,
 )}${isAdmin() ? '<option value="new">＋ 新增店铺</option>' : ""}</select></div>
 ${store.demo ? pill("模拟数据", "orange") : pill("美国站", "blue")}
 <div class="fill"></div><button class="search" data-action="search">${icon("search", 17)}<span>搜索商品 / SKU</span><kbd>/</kbd></button>
 ${isAdmin() ? `<button type="button" data-action="nav" data-v="connections" class="settings-link" aria-label="API 与 AI 设置" title="API 与 AI 设置">${icon("connections", 18)}<span>API 与 AI</span></button>` : ""}
 <div class="notify">${bare("nav", "团队任务", "bell", "task")}${active ? "<i></i>" : ""}</div>
 <button class="profile" data-action="profile"><b>${esc([...session.user.name][0].toUpperCase())}</b><span>${esc(session.user.name)}<small>${role[session.user.role]}</small></span>${icon("down", 14)}</button>
 </div><div class="content"><div class="heading"><h1>${titles[page]}</h1>
 <div class="actions">${["home", "daily"].includes(page) ? `<small class="daily-date">${icon("calendar", 15)} 美国中部时间 · ${R.matrix.dates[0]}</small>` : ""}${adPeriods.active() ? pill(adPeriods.range(adPeriods.active()), "blue") : !["home", "daily", "data", "task", "users", "connections"].includes(page) ? reportPeriod.button() : ""}
 ${["cube", "stock", "orders", "ads", "target"].includes(page) ? btn("export", "导出", "download", "primary") : ""}
 ${page === "task" && canWrite() ? btn("newtask", "新建任务", "plus", "primary") : ""}
 ${page === "data" ? btn("templates-all", "全部模板 ZIP", "download") + btn("report-catalog", "报表下载清单", "data") : ""}
 ${page === "ai" ? briefing.actions() : ""}
 ${page === "connections" && isAdmin() ? btn("connect-guide", "接入指南", "info") : ""}
 ${(page === "data" || (page === "connections" && !offline)) && isAdmin() ? btn("newstore", "新增店铺", "plus", "primary") : ""}
 ${page === "users" ? btn("newuser", "新增成员", "plus", "primary") : ""}</div></div>
 <div id="view"></div></div></main>`;
  const v = $("#view");
  if (
    !R.products.length &&
    !["daily", "task", "users", "data", "connections", "ads", "ai"].includes(page)
  ) {
    v.innerHTML = `<section class="panel first">${icon("shop", 40)}<h2>开始整理你的第一批商品</h2><p>这是独立的空白店铺。先导入商品目录，再按 SKU 匹配成本、订单和 WFS 库存。</p><div class="actions">${isAdmin() ? btn("nav", "API 与 AI 设置", "connections", "primary", "connections") : ""}${btn("nav", "打开数据中心", "data", "", "data")}</div></section>`;
    return;
  }
  const views = {
    home: overview,
    daily: salesBoard.view,
    cube: products,
    stock: inventory,
    orders: orders,
    ads: advertising,
    target: rivals,
    ai: brief,
    task: tasks,
    connections: integrations.view,
    data: center,
    users: users,
  };
  v.innerHTML = views[page]();
  salesBoard.labels();
  if ($("#grid")) renderGrid();
}
function go(k, f = "") {
  modal.close();
  reset();
  page = k;
  filter = f;
  paint();
  window.scrollTo(0, 0);
}
const hasComparison = () => reportPeriod.comparable(R.start, R.days);
function delta(a, b, invert = false) {
  if (!hasComparison() || a == null || b == null || b === 0) return '<span class="dim">—</span>';
  const change = ((a - b) / Math.abs(b)) * 100;
  return `<span class="delta ${change === 0 ? "" : change > 0 !== invert ? "positive" : "negative"}">${change === 0 ? "" : icon(change > 0 ? "up" : "fall", 13)}${Math.abs(change).toFixed(1)}%</span>`;
}
function curve(points) {
  if (!points.length) return "";
  let s = `M${points[0].join(" ")}`;
  for (let i = 1; i < points.length; i++) {
    const [x, y] = points[i],
      [a, b] = points[i - 1],
      mid = (x + a) / 2;
    s += ` C${mid} ${b} ${mid} ${y} ${x} ${y}`;
  }
  return s;
}
function spark(key, color) {
  let values = R.daily.map((d) => d[key]);
  if (values.length < 2 || values.some((v) => v == null)) return "";
  const min = Math.min(...values),
    span = Math.max(...values) - min || 1;
  const line = curve(
    values.map((v, i) => [(i * 90) / (values.length - 1), 30 - (27 * (v - min)) / span]),
  );
  return `<svg class="spark" viewBox="-1 0 92 38" aria-hidden="true"><defs><linearGradient id="s${key}" x1="0" y1="0" x2="0" y2="1"><stop stop-color="${color}" stop-opacity=".2"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs><path d="${line}V38H0Z" fill="url(#s${key})"/><path d="${line}" stroke="${color}" fill="none" stroke-width="2" stroke-linecap="round"/></svg>`;
}
function kpis() {
  const keys = [
    ["sales", "商品销售额", "dollar", "#3868fc"],
    ["orders", "有效订单", "bag", "#8057ed"],
    ["profit", "预估利润", "wallet", "#0ca78b"],
    ["spend", "广告花费", "ads", "#ee902b"],
  ];
  return `<div class="kpis">${keys
    .map(([k, title, ic, c]) => {
      const val = R.total[k],
        show = k === "spend" && R.covered < days && val === 0 ? null : val;
      return `<section class="panel kpi" style="--c:${c}"><div class="klabel"><span>${icon(ic, 17)}</span>${title}${k === "spend" && R.covered < days ? pill("待核对", "orange") : ""}</div>
 <strong>${k === "orders" ? num(show) : usd(show)}</strong><div class="kbottom">${k === "spend" && R.covered < days ? "已录入部分" : val == null ? "数据待补齐" : `${delta(val, R.before[k], k === "spend")}<span>较上期</span>`}</div>${spark(k, c)}</section>`;
    })
    .join("")}</div>`;
}

function chart(series = R.daily) {
  const opts =
    metric === "orders"
      ? [["orders", "有效订单", "#3868fc"]]
      : [
          ["sales", "销售额", "#3868fc"],
          [
            R.total.profit === null ? "pre" : "profit",
            R.total.profit === null ? "广告前利润" : "预估利润",
            "#0db398",
          ],
        ];
  const keys = opts.filter(([k]) => series.every((d) => d[k] != null)),
    values = series.flatMap((d) => keys.map(([k]) => d[k]));
  const min = Math.min(0, ...values),
    max = Math.max(...values, 1);
  const unit = Math.max(1, 10 ** Math.floor(Math.log10((max - min) / 4))),
    step = Math.ceil((max - min) / 4 / unit) * unit;
  const floor = Math.floor(min / step) * step,
    ceil = Math.ceil(max / step) * step;
  const dy = (v) => 6 + ((ceil - v) / (ceil - floor)) * 176;
  const dx = (i) => (series.length === 1 ? 300 : 4 + (i * 592) / (series.length - 1));
  const labels = Array.from({ length: Math.min(7, series.length) }, (_, i) =>
    series.length === 1 ? 0 : Math.round((i * (series.length - 1)) / Math.min(6, series.length - 1)),
  );
  const left = (i) => (i === 0 ? 0 : (dx(i - 1) + dx(i)) / 12);
  const ticks = Array.from(
    { length: Math.round((ceil - floor) / step) + 1 },
    (_, i) => floor + i * step,
  );
  const tick = (v) =>
    metric === "orders" ? num(v) : Math.abs(v) >= 100000 ? "$" + num(v / 100000) + "k" : usd(v, 0);
  return `<div class="legend">${keys.map(([, label, c]) => `<span><i style="background:${c}"></i>${label}</span>`).join("")}</div>
 <div class="plot"><div class="ylabels">${ticks.map((t) => `<small style="top:${dy(t) / 1.9}%">${tick(t)}</small>`).join("")}</div>
 <div class="graph">
 <svg viewBox="0 0 600 190" preserveAspectRatio="none" role="img" aria-label="每日经营趋势">
 <defs><linearGradient id="blueArea" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#396aff" stop-opacity=".20"/><stop offset="1" stop-color="#396aff" stop-opacity=".01"/></linearGradient></defs>
 ${ticks.map((t) => `<path d="M0 ${dy(t)}H600" stroke="#dfe5ef" stroke-width="1" stroke-dasharray="4 4"/>`).join("")}
 ${keys
   .map(([key, , color], j) => {
     const points = series.map((d, i) => [dx(i), dy(d[key])]);
     const line = curve(points);
     return `${j ? "" : `<path d="${line}V${dy(0)}H${dx(0)}Z" fill="url(#blueArea)"/>`}<path d="${line}" stroke="${color}" fill="none" stroke-width="2.6" stroke-linecap="round" vector-effect="non-scaling-stroke"/>
 ${series.length <= 15 ? points.map(([x, y]) => `<circle cx="${x}" cy="${y}" r="3" fill="white" stroke="${color}" stroke-width="1.6"/>`).join("") : ""}`;
   })
   .join("")}</svg>
 ${series.map((d, i) => `<div class="hover" style="width:${(i === series.length - 1 ? 100 : left(i + 1)) - left(i)}%;left:${left(i)}%"><div class="tip ${i >= series.length / 2 ? "flip" : ""}">${d.day}${keys.map(([k, label]) => `<div>${label}　${k === "orders" ? num(d[k]) : usd(d[k])}</div>`).join("")}</div></div>`).join("")}
 <div class="xlabels">${labels.map((i) => `<small style="position:absolute;left:${dx(i) / 6}%;transform:translateX(-50%)">${dateText(series[i].day)}</small>`).join("")}</div>
 </div></div>`;
}
const lost = (p) => p.stats.profit != null && p.stats.profit < 0;
const urgent = (p) => ["empty", "urgent"].includes(p.risk);
const unpublished = (p) => p.listing.toUpperCase() !== "PUBLISHED";
const waste = (t) => !t.attributed && t.spend > 0 && t.clicks >= 20;
const priceGap = (p) => p.rivals.length && p.rivals[0].price < p.price;
const declining = (p) => hasComparison() && p.before.sales > 0 && p.stats.sales < p.before.sales * 0.7;
const alerts = () => [
  ["stock", "断货风险", "stock", "urgent", R.products.filter(urgent), "red", "款"],
  ["trend", "预估亏损", "cube", "loss", R.products.filter(lost), "orange", "款"],
  ["ads", "高点击无归因销售", "ads", "waste", R.terms.filter(waste), "purple", "组"],
  ["cube", "发布状态待核查", "target", "unpub", R.products.filter(unpublished), "blue", "款"],
];
function warnings() {
  let msgs = [];
  if (R.total.missing) msgs.push(`${num(R.total.missing)} 件商品缺历史成本`);
  if (R.covered < days) msgs.push(`广告完整性已确认 ${R.covered} / ${days} 天`);
  if (!R.total.units) msgs.push("此周期没有有效订单，请检查报表范围");
  else if (!store.demo && (!R.earliest || R.earliest > R.start))
    msgs.push("订单记录仅从 " + R.earliest + " 开始");
  if (!store.demo && R.latest && R.latest < R.end)
    msgs.push("最近订单日期 " + R.latest + "，请检查同步范围");
  return msgs.length
    ? hint(msgs.join("，") + "。部分指标暂不计算。" + link("nav", "核对数据", "data"), "amber")
    : "";
}
function overview() {
  return `${salesBoard.view()}<div class="heading period-tools"><h2>周期经营指标</h2><div class="actions">${reportPeriod.button()}${btn("export", "导出", "download")}</div></div>${warnings()}${kpis()}<div class="duo">
 <section class="panel box trend"><div class="row"><h2>经营趋势</h2><div class="fill"></div><div class="segments">${[
   ["sales", "金额"],
   ["orders", "订单"],
 ]
   .map(([k, t]) => btn("metric", t, "", k === metric ? "on" : "", k))
   .join("")}</div></div>${chart()}</section>
 <section class="panel box alert"><div class="row"><h2>重点关注</h2><div class="fill"></div>${link("nav", "查看简报 →", "ai")}</div>
 <div class="alertlist">${alerts()
   .map(
     ([ic, t, k, f, items, c, unit]) =>
       `<button class="alertrow" data-action="alert" data-v="${k}:${f}"><span class="tile ${c}">${icon(ic, 18)}</span>${t}<div class="fill"></div><b>${items.length}</b><small>${unit}</small>${icon("right", 15)}</button>`,
   )
   .join("")}</div></section></div>
 <section class="panel"><div class="panelhead"><h2>商品表现</h2>${pill(R.products.length + " SKU")}<div class="fill"></div>${link("nav", "全部商品 →", "cube")}</div>${table(R.products.slice(0, 5), homeCols(), false)}</section>`;
}
const productCell = (p) =>
  `<button class="product" data-action="detail" data-v="${esc(p.sku)}">${thumb(p)}<span><b title="${esc(p.title)}">${esc(p.title)}</b><small>${esc(p.sku)}</small></span></button>`;
const status = (p) => pill(...risks[p.risk]) + (p.stale ? " " + pill("快照过期", "orange") : "");
const profit = (v) =>
  v == null ? "—" : `<span class="${v < 0 ? "negative" : "positive"}">${usd(v)}</span>`;
const prod = ["商品 / SKU", (p) => p.sku, (_, p) => productCell(p)];
const get = (k, l, fmt = num) => [l, (p) => p.stats[k], (v) => fmt(v)];
const rate = [
  "利润率",
  (p) => (p.stats.sales && p.stats.profit != null ? p.stats.profit / p.stats.sales : null),
  (v) => ratio(v, 1),
];
const stockCol = ["WFS 可售", (p) => p.stock, num];
const statCol = ["库存状态", (p) => risks[p.risk][0], (_, p) => status(p)];
const jump = ["", () => "", (_, p) => bare("detail", "查看明细", "right", p.sku)];
const skuCol = ["SKU", (p) => p.sku, (v) => link("detail", v, v)];
const moneyCol = (label, key) => [label, (p) => p[key], (v) => usd(v)];
const homeCols = () => [
  prod,
  get("sales", "销售额", usd),
  get("units", "销量"),
  get("profit", "预估利润", profit),
  rate,
  get("spend", "广告花费", usd),
  stockCol,
  statCol,
  jump,
];
function table(data, cols, sortable = true) {
  if (!data.length) return noData("没有符合条件的记录");
  return `<div class="scroll"><table><thead><tr>${cols.map(([label], i) => `<th>${sortable && label ? btn("sort", label + (orderBy === i ? (desc ? " ↓" : " ↑") : ""), "", "sort", i) : esc(label)}</th>`).join("")}</tr></thead><tbody>${data.map((p) => `<tr>${cols.map(([, fn, fmt]) => `<td>${fmt ? fmt(fn(p), p) : esc(fn(p))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}
function filtered() {
  let ls = list.filter(
    (p) =>
      [
        p.title,
        p.sku,
        p.po,
        p.event,
        p.rival,
        p.reason,
        p.subject,
        p.campaign,
        p.term,
        p.campaign_name,
        p.group_name,
        p.group,
        p.item,
        p.search,
        p.match,
        ...(p.rivals || []).map((x) => x.rival),
      ].some((v) => v && String(v).toLowerCase().includes(term.toLowerCase())) || !term,
  );
  if (orderBy !== "" && columns[orderBy])
    ls.sort((a, b) => {
      const fn = columns[orderBy][1],
        x = fn(a),
        y = fn(b);
      if (x == null || y == null) return (x == null) - (y == null);
      return (
        (desc ? -1 : 1) * (typeof x === "number" ? x - y : String(x).localeCompare(String(y), "zh-CN"))
      );
    });
  return ls;
}
function renderGrid() {
  const ls = filtered(),
    count = Math.max(1, Math.ceil(ls.length / 12));
  pageNo = Math.max(0, Math.min(pageNo, count - 1));
  $("#grid").innerHTML =
    table(ls.slice(pageNo * 12, pageNo * 12 + 12), columns) +
    `<div class="pager"><small>共 ${ls.length} 条</small><div class="fill"></div>${pageNo ? bare("prev", "上一页", "left") : ""}${pageNo + 1} / ${count}${pageNo + 1 < count ? bare("next", "下一页", "right") : ""}</div>`;
}
function grid(ls, cols, filters = [], extra = "") {
  const f = filters.find(([k]) => k === filter);
  list = f ? ls.filter(f[2]) : ls;
  columns = cols;
  return `<section class="panel"><div class="panelhead wrap">${filters.length ? `<select id="filter" aria-label="筛选">${opts([["", "全部"], ...filters.map(([k, t, fn]) => [k, t + " · " + ls.filter(fn).length])], filter)}</select>` : ""}
 <label class="finder">${icon("search", 16)}<input placeholder="输入关键词筛选" aria-label="行搜索" id="find" value="${esc(term)}"></label><div class="fill"></div>${extra}</div><div id="grid"></div></section>`;
}
function stats(values) {
  return `<section class="panel stats">${values.map(([t, v, d]) => `<div><small>${t}</small><b>${v}</b><small>${d || ""}</small></div>`).join("")}</section>`;
}
function products() {
  const a = R.total;
  return (
    warnings() +
    stats([
      ["销售额", usd(a.sales), num(a.units) + " 件"],
      ["广告前利润", usd(a.pre), "含已录入的退款损失"],
      ["预估利润", profit(a.profit), "利润率 " + ratio(a.profit, a.sales)],
      [
        "结算口径利润",
        usd(a.settled),
        a.unmatched ? num(a.unmatched) + " 个商品日待核对" : "以归属日净回款计算",
      ],
    ]) +
    grid(
      R.products,
      [
        prod,
        get("sales", "销售额", usd),
        get("units", "件数"),
        get("pre", "广告前利润", usd),
        get("spend", "广告费", usd),
        get("profit", "预估利润", profit),
        rate,
        get("settled", "结算利润", usd),
        jump,
      ],
      [
        ["loss", "预估亏损", lost],
        ["missing", "缺少成本", (p) => !p.cost || p.stats.missing],
        ["fall", "销售额降幅超 30%", declining],
      ],
      btn("explain", "计算口径", "info"),
    )
  );
}
function inventory() {
  const a = R.products,
    b = a.filter((p) => p.buy > 0),
    sum = (ls, fn) => ls.reduce((v, p) => v + fn(p), 0);
  const cost = sum(b, (p) => (p.cost ? p.cost.purchase * p.buy : 0));
  return (
    (R.shortHistory
      ? hint(
          "未发现覆盖 30 天的历史订单。日均销量仍按 30 天计算，补货建议可能偏低，请补齐订单后再采购。",
          "amber",
        )
      : "") +
    stats([
      [
        "WFS 可售",
        num(sum(a, (p) => p.stock || 0)),
        a.filter((p) => p.stock === null).length + " 款待导入",
      ],
      ["断货风险", a.filter(urgent).length + " 款", "含当前缺货"],
      ["建议补货", num(sum(b, (p) => p.buy)) + " 件", b.length + " 个 SKU"],
      [
        "预估采购货值",
        usd(cost),
        b.some((p) => !p.cost) ? "部分成本未知，仅计已知部分" : "按当前采购单价",
      ],
    ]) +
    hint(
      `库存为最新快照。以过去 30 个完整日的销量估算，目标 ${store.lead + store.safety + store.cycle} 天（交期 ${store.lead} + 安全 ${store.safety} + 补货周期 ${store.cycle}）。延迟到货需另行检查。` +
        (isAdmin() ? link("plan", "设置参数") : ""),
    ) +
    grid(
      a,
      [
        prod,
        stockCol,
        ["在途", (p) => p.inbound, num],
        ["预计可售日", (p) => p.eta || "—"],
        ["日均销量", (p) => p.daily, num],
        ["可售天数", (p) => p.cover, num],
        ["建议补货", (p) => p.buy, (v) => `<b>${num(v)}</b>`],
        statCol,
        ["快照日", (p) => p.asof || "—"],
        jump,
      ],
      [
        ["urgent", "断货风险", urgent],
        ["buy", "建议补货", (p) => p.buy > 0],
        ["late", "到货前可能断货", (p) => p.delayed],
        ["high", "积压或无动销", (p) => ["excess", "idle"].includes(p.risk)],
        ["stale", "快照过期 / 缺失", (p) => p.stale || !p.asof],
      ],
    )
  );
}
function orders() {
  const a = R.total;
  return (
    stats([
      ["有效订单", num(a.orders), "按 PO 去重"],
      ["已取消", num(a.cancelled), "整单取消"],
      ["有效件数", num(a.units), "含尚未发货"],
      ["退款净损失", usd(a.refunds), "按事件发生日"],
    ]) +
    hint("下方展示所选区间最近 250 行订单或退款，汇总覆盖整个区间。可在商品明细核对单个 SKU。") +
    `<div class="tabs">${btn("tab", "订单行", "", tab !== "refunds" ? "on" : "", "sales")}${btn("tab", "退款明细", "", tab === "refunds" ? "on" : "", "refunds")}</div>` +
    (tab === "refunds"
      ? grid(R.refunds, [
          ["事件号", (p) => p.event],
          skuCol,
          ["日期", (p) => p.day],
          moneyCol("净损失", "amount"),
          ["原因", (p) => p.reason],
        ])
      : grid(
          R.orders,
          [
            ["PO 单号", (p) => p.po],
            ["行", (p) => p.line],
            skuCol,
            ["下单日", (p) => p.day],
            ["件数", (p) => p.units],
            moneyCol("行金额", "sales"),
            ["状态", (p) => p.status, (v) => pill(v, v === "Cancelled" ? "red" : "blue")],
          ],
          [
            ["cancel", "取消", (p) => p.status === "Cancelled"],
            ["new", "未发货", (p) => ["Created", "Acknowledged"].includes(p.status)],
          ],
        ))
  );
}
function advertising() {
  if (adPeriods.active()) return adPeriods.view(adPeriods.active());
  const view = R.adViews?.[tab];
  const rows = view?.rows || R.terms;
  const sum = (k) => rows.reduce((n, row) => n + row[k], 0);
  const a = view
    ? { spend: sum("spend"), attributed: sum("attributed"), clicks: sum("clicks") }
    : R.total;
  return (
    reportFiles.intro() +
    adPeriods.chooser() +
    reportFiles.views() +
    (view
      ? hint(
          esc(session.adReports[view.level][0]) +
            " · " +
            esc(view.window) +
            " · 只显示这份报表的汇总，不计入商品利润和运营简报。",
        )
      : warnings()) +
    stats([
      ["已录入花费", usd(a.spend)],
      ["广告归因销售额", usd(a.attributed)],
      [
        "ACOS",
        ratio(a.spend, a.attributed),
        "ROAS " + (a.spend ? (a.attributed / a.spend).toFixed(2) : "—"),
      ],
      view
        ? ["广告点击", num(a.clicks), "平均 CPC " + usd(a.clicks ? a.spend / a.clicks : null)]
        : ["TACOS", R.covered === days ? ratio(a.spend, a.sales) : "—", "广告花费 ÷ 商品销售额"],
    ]) +
    (view
      ? ""
      : hint(
          "高点击无归因按至少 20 次点击、花费大于零筛选。核对归因窗口后，到数据中心确认广告覆盖日期。" +
            link("adsimport", "去核对"),
        )) +
    grid(
      rows,
      [
        ["活动", (p) => p.campaign],
        ...(view ? [] : [skuCol]),
        ["关键词 / 分组", (p) => p.term],
        ["点击", (p) => p.clicks],
        moneyCol("花费", "spend"),
        ["CPC", (p) => (p.clicks ? p.spend / p.clicks : null), (v) => usd(v)],
        moneyCol("归因销售", "attributed"),
        ["ACOS", (p) => (p.attributed ? p.spend / p.attributed : null), (v) => ratio(v, 1)],
        ["ROAS", (p) => (p.spend ? p.attributed / p.spend : null), num],
      ],
      [
        ["waste", "高点击无归因", waste],
        ["high", "ACOS 超 40%", (p) => p.attributed > 0 && p.spend / p.attributed > 0.4],
      ],
    )
  );
}
function rivals() {
  const a = R.products;
  return (
    stats([
      ["当前商品", a.length],
      ["发布状态待查", a.filter(unpublished).length],
      ["有对标记录", a.filter((p) => p.rivals.length).length],
      ["标价高于对标", a.filter(priceGap).length],
    ]) +
    hint(
      "显示每个对标商品最新记录中的最低价。请核对规格、运费和观察日期后再考虑调价。点击商品添加观察记录。",
    ) +
    grid(
      a,
      [
        prod,
        [
          "发布状态",
          (p) => p.listing,
          (v) => pill(v, v.toUpperCase() === "PUBLISHED" ? "green" : "orange"),
        ],
        moneyCol("标价", "price"),
        ["最低价对标", (p) => p.rivals[0]?.rival || "—"],
        ["对标价", (p) => p.rivals[0]?.price, (v) => usd(v)],
        ["观察日", (p) => p.rivals[0]?.day || "—"],
        ["价差", (p) => (p.rivals.length ? p.price - p.rivals[0].price : null), (v) => usd(v)],
        jump,
      ],
      [
        ["unpub", "状态待查", unpublished],
        ["gap", "标价更高", priceGap],
        ["none", "未添加对标", (p) => !p.rivals.length],
      ],
    )
  );
}

function brief() {
  const advice = [
    [
      "先核对可售库存",
      "stock",
      "urgent",
      R.products.filter(urgent).sort((a, b) => (a.cover || 0) - (b.cover || 0)),
      (p) =>
        `可售 ${num(p.stock)} 件，日均 ${num(p.daily)} 件。${p.delayed ? "预计到货前出现缺口，请确认加急方案。" : "请核对交期和在途数量。"}`,
    ],
    [
      "复查单品亏损",
      "cube",
      "loss",
      R.products.filter(lost).sort((a, b) => a.stats.profit - b.stats.profit),
      (p) =>
        `预估亏损 ${usd(-p.stats.profit)}，广告费 ${usd(p.stats.spend)}，退款损失 ${usd(p.stats.refunds)}。请复核费用与成交价。`,
    ],
    [
      "销售额下降超过 30%",
      "cube",
      "fall",
      R.products.filter(declining),
      (p) => `从 ${usd(p.before.sales)} 降至 ${usd(p.stats.sales)}。检查断货、发布状态和广告变动。`,
    ],
    [
      "核查广告归因",
      "ads",
      "waste",
      R.terms.filter(waste),
      (p) =>
        `${esc(p.campaign)} · ${esc(p.term)}，${p.clicks} 次点击已花费 ${usd(p.spend)}，暂无归因销售。`,
    ],
    [
      "复核发布状态",
      "target",
      "unpub",
      R.products.filter(unpublished),
      (p) => `当前状态 ${esc(p.listing)}，请到 Seller Center 核对原因。`,
    ],
  ];
  return (
    warnings() +
    briefing.summary() +
    advice
      .filter(([, , f]) => briefing.section(f))
      .map(
        ([t, k, f, ls, fn]) =>
          `<section class="panel box brief-advice"><div class="row"><h2>${t}</h2>${pill(ls.length)}<div class="fill"></div>${link("alert", "全部 →", k + ":" + f)}</div>${
            ls.length
              ? ls
                  .slice(0, 3)
                  .map(
                    (p) =>
                      `<div class="advice">${link("detail", p.sku, p.sku)}<span>${fn(p)}</span>${canWrite() ? btn("follow", "跟进", "plus", "", p.sku) : ""}</div>`,
                  )
                  .join("")
              : "<p>暂无符合条件的记录。</p>"
          }</section>`,
      )
      .join("")
  );
}
function tasks() {
  return (
    stats(
      Object.entries(taskNames)
        .map(([k, t]) => [t, R.tasks.filter((x) => x.state === k).length])
        .concat([["已逾期", R.tasks.filter((t) => t.due < session.today && t.state !== "done").length]]),
    ) +
    grid(
      R.tasks,
      [
        ["跟进事项", (p) => p.subject, (v) => `<span class="multiline">${esc(v)}</span>`],
        skuCol,
        ["负责人", (p) => R.members.find((m) => m.id === p.owner)?.name || "需重新分配"],
        [
          "到期日",
          (p) => p.due,
          (v, p) => (p.state !== "done" && v < session.today ? pill(v, "red") : v),
        ],
        [
          "状态",
          (p) => p.state,
          (v) => pill(taskNames[v], v === "done" ? "green" : v === "doing" ? "blue" : "orange"),
        ],
        ["", () => "", (_, t) => (canWrite() ? link("task", "编辑", t.id) : "")],
      ],
      Object.entries(taskNames)
        .map(([k, t]) => [k, t, (p) => p.state === k])
        .concat([["me", "我的任务", (p) => p.owner === session.user.id]]),
    )
  );
}
function users() {
  if (!offline)
    api("users")
      .then((data) => {
        if ($("#accounts")) {
          $("#accounts").innerHTML = userTable(data);
          session.accounts = data;
        }
      })
      .catch(problem);
  const userTable = (data) =>
    table(
      data,
      [
        ["账号", (p) => p.name],
        ["角色", (p) => role[p.role]],
        [
          "店铺",
          (p) =>
            p.role === "admin"
              ? "全部"
              : session.stores
                  .filter((s) => p.stores.includes(s.id))
                  .map((s) => s.name)
                  .join("，"),
        ],
        ["状态", (p) => p.active, (v) => (v ? pill("正常", "green") : pill("停用"))],
        [
          "",
          () => "",
          (_, p) => (p.role === "admin" ? link("password", "修改密码") : link("user", "编辑", p.id)),
        ],
      ],
      false,
    );
  return (
    hint(
      "管理员维护店铺、成本、结算和成员。运营可导入业务数据和跟进任务。只读成员也可查看授权店铺的财务数据及导出表格。",
    ) +
    `<section class="panel" id="accounts">${offline ? userTable([{ ...session.user, active: true }]) : noData("正在读取成员")}</section>`
  );
}
function center() {
  const spec = session.specs[kind],
    allowed = !offline && canWrite() && (isAdmin() || !["costs", "payouts"].includes(kind));
  return `${store.demo ? hint("当前是模拟店铺。请单独新增空白店铺录入真实数据，避免与示例混合。", "amber") : ""}
 <div class="twocol report-center"><section class="panel box stack"><h2>导入报表</h2>
 <label>数据类型<select id="kind">${opts(reportFiles.options(), kind)}</select></label>
 ${reportFiles.source(kind)}
 ${reportFiles.picker(kind, allowed)}
 <div class="spec"><b>标准模板 · 主键　${esc(spec.keys)}</b><p>${esc(spec.notes)}</p>
 <div class="actions">${btn("template", "下载模板（含示例）", "download")} ${link("example", "查看填表示例")}</div>
 <small class="template-note">第一行是表头，请保留。第二行是示例，请替换成真实数据。</small></div>
 </section><div class="stack"><section class="panel box stack"><div class="row"><h2>Marketplace API</h2>${integrations.marketStatus()}</div>
 <p>管理员可预览商品、WFS 订单和可售库存。确认后仅导入本机。若字段不匹配，请使用 CSV。</p>
 ${isAdmin() ? btn("nav", "API 与 AI 设置", "connections", "", "connections") : ""}
 ${
   store.ready && isAdmin()
     ? `<form id="sync" class="stack">${select(
         "拉取内容",
         "kind",
         [
           ["products", "商品目录"],
           ["orders", "订单（近 7 天）"],
           ["stock", "WFS 可售库存（试验）"],
         ],
         "products",
       )}${submit("只读拉取预览")}</form>`
     : ""
 }</section>
 <section class="panel box stack"><div class="row"><h2>广告数据完整性</h2>${pill("手工核对", "purple")}</div><p>导入广告后，确认日期内所有花费都已录入。无广告的日期也应确认。未录入的 SKU 将按零花费计算。</p>${canWrite() ? btn("coverage", "核对日期", "calendar") : ""}</section></div></div>
 <section class="panel"><div class="panelhead"><h2>操作记录</h2><small>最近 80 条 · 美国中部时间</small></div>${table(
   R.log,
   [
     ["时间", (r) => localTime(r.at)],
     ["操作账号", (r) => r.actor],
     ["事件", (r) => r.action],
   ],
   false,
 )}</section>`;
}
const explain = `<p>金额为美元。按美国中部下单日统计非取消订单行，商品销售额不含税和买家运费。按采购订单号（PO）去重。</p><p>广告前利润 = 销售额 − 货品成本（采购、头程、关税）− WFS 配送和仓储分摊 − 按行估算的佣金 − 退款净损失。</p><p>预估利润 = 广告前利润 − 已确认覆盖全周期的广告花费。按订单日匹配当时的成本版本。无历史成本时不填零。</p><p>结算口径利润 = 按 SKU 和销售归属日整理的净回款 − 货品成本 − 广告费。请确认回款中未重复扣广告或成本。结算未匹配完整时显示 —。</p><p>所有计算以本机已录入的数据为准，不含未录入的费用。导入不完整、断货、季节性都会影响判断。</p>`;
function familyOf(sku) {
  return R.matrix.groups.find((g) => g.children.some((c) => c.sku === sku));
}
function detail(sku) {
  const parent = familyOf(sku);
  const p = R.products.find((x) => x.sku === sku);
  if (!p) return;
  const a = p.stats,
    c = p.cost;
  const fixed = c ? c.purchase + c.freight + c.duty + c.wfs + c.storage : null;
  const breakeven = c && c.fee < 10000 ? Math.ceil((fixed * 10000) / (10000 - c.fee)) : null;
  dialog(
    "商品明细",
    `<div class="stack">
 <div class="row">${thumb(p)}<div class="fill"><h2>${esc(p.title)}</h2><small>${esc(sku)} · ${usd(p.price)} · ${esc(p.listing)}</small></div>${canWrite() ? btn("follow", "跟进", "plus", "primary", sku) : ""}</div>
 <div class="row"><span>父体　${parent ? esc(parent.title) + " · " + esc(parent.sku) : "独立 SKU"}</span><div class="fill"></div>${!offline && canWrite() ? link("family", "调整归属", sku) : ""}</div>
 <div class="row"><b>${R.start} 至 ${R.end}</b><div class="fill"></div>${link("explain", "计算口径")}</div>
 <div class="facts">${[
   ["商品销售额", usd(a.sales)],
   ["销量", a.units],
   ["货品成本", a.missing ? "—" : usd(a.goods)],
   ["平台及履约费", a.missing ? "—" : usd(a.fees)],
   ["退款净损失", usd(a.refunds)],
   ["已录广告费", usd(a.spend)],
   ["预估利润", profit(a.profit)],
   ["预估利润率", ratio(a.profit, a.sales)],
   ["结算口径利润", usd(a.settled)],
 ]
   .map(([t, v]) => `<div><small>${t}</small><b>${v}</b></div>`)
   .join("")}</div>
 ${a.missing || R.covered !== days ? hint("存在成本缺失或广告数据待确认，利润暂不完整。", "amber") : ""}
 <div class="row"><h2>WFS 库存</h2>${status(p)}<div class="fill"></div>${canWrite() ? link("stockedit", "更新快照", sku) : ""}</div>
 <p>${p.asof || "未导入"} · 可售 ${num(p.stock)} 件，在途 ${num(p.inbound)} 件${p.eta ? "（预计 " + p.eta + " 可售）" : ""}。<br>日均销量 ${p.daily}，预计可售 ${num(p.cover)} 天。${p.need ? "估计耗尽日 " + p.need + "。" : ""}</p>
 ${hint(`${R.shortHistory ? "订单历史可能不足 30 天，请先核对销量。" : ""}目标 ${store.lead + store.safety + store.cycle} 天，已计入 ${num(p.eligible)} 件在途。建议补货 ${num(p.buy)} 件。${p.delayed ? "到货前存在缺口，请先核对加急补货。" : ""}${p.stale ? "库存快照已超过两天，请先更新。" : ""}`, p.delayed || p.stale ? "amber" : "")}
 <div class="row"><h2>成本与定价</h2><div class="fill"></div>${isAdmin() ? link("cost", "新增成本版本", sku) : ""}</div>
 ${c ? `<p>当前单位成本 ${usd(fixed)}，佣金 ${num(c.fee / 100)}%。未含广告及退款的保本售价约 ${usd(breakeven)}。按当前标价估算，单件广告上限 ${usd(p.price - fixed - Math.round((p.price * c.fee) / 10000))}。</p>` : "<p>暂无生效的成本记录。</p>"}
 ${c ? btn("calculator", "售价与广告试算", "percent", "", sku) : ""}<div id="history"></div><div class="row"><h2>对标记录</h2><div class="fill"></div>${canWrite() ? link("rival", "新增观察", sku) : ""}</div>
 ${table(p.rivals, [["对标商品", (r) => r.rival], ["日期", (r) => r.day], moneyCol("价格", "price")], false)}
 <div id="single"></div></div>`,
    true,
  );
  if (!offline) {
    const el = $("#history"),
      single = $("#single");
    api(path(`report?days=${days}&end=${end}&sku=${encodeURIComponent(sku)}`))
      .then((data) => {
        el.innerHTML = table(
          data.products[0].costs,
          [
            ["生效日期", (c) => c.effective],
            moneyCol("采购", "purchase"),
            moneyCol("头程", "freight"),
            moneyCol("关税", "duty"),
            moneyCol("配送", "wfs"),
            moneyCol("仓储", "storage"),
            ["佣金", (c) => num(c.fee / 100) + "%"],
          ],
          false,
        );
        single.innerHTML =
          "<h2>订单行 · 最近 20 条</h2>" +
          table(
            data.orders.slice(0, 20),
            [
              ["订单", (r) => r.po],
              ["日期", (r) => r.day],
              ["件数", (r) => r.units],
              moneyCol("销售额", "sales"),
              ["状态", (r) => r.status],
            ],
            false,
          );
      })
      .catch(problem);
  }
}
function taskDialog(t = {}, sku = "") {
  const owners = R.members.filter((m) => m.role !== "viewer").map((m) => [m.id, m.name]);
  dialog(
    t.id ? "编辑任务" : "新建任务",
    `<form class="stack" id="savetask"><input type="hidden" name="id" value="${t.id || 0}">
 ${field("跟进事项", "subject", t.subject || "", "text", 'maxlength="160" required')}
 ${select("关联商品", "sku", [["", "无关联"], ...R.products.map((p) => [p.sku, p.sku + " · " + p.title])], t.sku || sku)}
 ${select("负责人", "owner", owners, t.owner || session.user.id)}${field("截止日", "due", t.due || dateOff(session.today, 1), "date", "required")}
 ${select("进度", "state", Object.entries(taskNames), t.state || "open")}${submit("保存任务")}</form>`,
  );
}
function userDialog(a = {}) {
  dialog(
    a.id ? "编辑成员" : "新增成员",
    `<form id="account" class="stack"><input type="hidden" name="id" value="${a.id || 0}">${field("账号", "name", a.name, "text", 'required maxlength="36" autocomplete="off"')}${field(a.id ? "重置密码（留空保留）" : "初始密码 · 至少 10 个字符", "password", "", "password", (a.id ? "" : "required ") + 'minlength="10" maxlength="256" autocomplete="new-password"')}
 ${select(
   "角色",
   "role",
   [
     ["operator", "运营"],
     ["viewer", "只读"],
   ],
   a.role,
 )}<b>授权店铺</b>${session.stores.map((s) => `<label class="check"><input name="stores" type="checkbox" value="${s.id}" ${(a.stores || [store.id]).includes(s.id) ? "checked" : ""}>${esc(s.name)}</label>`).join("")}
 <label class="check"><input type="checkbox" name="active" ${a.active === 0 ? "" : "checked"}>允许登录</label>${submit("保存并更新权限")}</form>`,
  );
}

function edit(kind, sku) {
  const p = R.products.find((p) => p.sku === sku),
    c = p.cost;
  const n = (label, k, v, step = ".01") =>
    field(label, k, v, "number", `min="0" step="${step}" required`);
  const parent = familyOf(sku);
  const fields =
    kind === "variants"
      ? field("父体编号", "parent", parent?.sku || "", "text", 'list="parent-codes" maxlength="160"') +
        field("父体名称", "parent_title", parent?.title || "", "text", 'maxlength="160"') +
        `<datalist id="parent-codes">${R.matrix.groups
          .filter((g) => g.children.length)
          .map((g) => `<option value="${esc(g.sku)}">${esc(g.title)}</option>`)
          .join("")}</datalist>`
      : kind === "costs"
        ? field("生效日期", "effective", session.today, "date", "required") +
          [
            ["采购", "purchase"],
            ["头程", "freight"],
            ["关税", "duty"],
            ["WFS 配送", "wfs"],
            ["仓储分摊", "storage"],
            ["佣金 %", "fee"],
          ]
            .map(([t, k]) => n(t, k, c ? c[k] / 100 : ""))
            .join("")
        : kind === "rivals"
          ? field("观察日期", "day", session.today, "date", "required") +
            field("对标商品", "rival", "", "text", "required") +
            n("含运费价格", "price", "")
          : field("快照日", "asof", session.today, "date", "required") +
            n("可售库存", "stock", p.stock, 1) +
            n("在途件数", "inbound", p.inbound, 1) +
            field("预计可售日", "eta", p.eta, "date");
  dialog(
    session.specs[kind].label,
    `<form id="edit" class="stack"><b>${esc(sku)}</b><input type="hidden" name="sku" value="${esc(sku)}"><input type="hidden" name="kind" value="${kind}">
 ${hint(session.specs[kind].notes)}<div class="formgrid">${fields}</div>${submit("核对变更")}</form>`,
  );
}
function csvRow(values, safe = false) {
  return values
    .map((v) => {
      let text = String(v ?? "");
      if (safe && typeof v === "string" && /^\s*[=+\-@\t\r]/.test(text)) text = "'" + text;
      return '"' + text.replaceAll('"', '""') + '"';
    })
    .join(",");
}
function downloadFile(filename, blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}
function download(name, csv) {
  downloadFile(name + ".csv", new Blob(["\ufeff", csv], { type: "text/csv;charset=utf-8;" }));
}
function templateExample() {
  const s = session.specs[kind];
  const labels = {
    sku: "卖家 SKU",
    title: "商品名称",
    price: "美元标价",
    listing: "发布状态",
    parent: "父体编号",
    parent_title: "父体名称",
    stock: "可售件数",
    inbound: "在途件数",
    eta: "预计可售日",
    asof: "快照日",
    effective: "生效日",
    purchase: "单件采购",
    freight: "单件头程",
    duty: "单件关税",
    wfs: "单件配送",
    storage: "单件仓储",
    fee: "佣金率（%）",
    po: "采购订单号",
    line: "订单行号",
    day:
      {
        orders: "下单日",
        refunds: "损失归属日",
        payouts: "销售归属日",
        rivals: "观察日",
        ads: "广告日期",
      }[kind] || "日期",
    units: "有效件数",
    sales: "行销售额",
    status: "订单状态",
    event: "退款事件号",
    amount: "净损失",
    reason: "退款原因",
    campaign: "活动 ID",
    term: "关键词或分组",
    clicks: "点击量",
    spend: "广告花费",
    attributed: "归因销售额",
    net: "净回款",
    rival: "竞品标识",
  };
  dialog(
    s.label + " · 填表示例",
    `<div class="stack"><p>${esc(s.notes)}</p>
     <div class="example-fields"><table><thead><tr><th scope="col">英文列名与含义</th><th scope="col">第 2 行示例</th></tr></thead><tbody>${s.fields
       .split(",")
       .map(
         (field, i) =>
           `<tr><td><code>${esc(field)}</code><span>${esc(labels[field] || field)}</span></td><td><b>${esc(s.example[i])}</b></td></tr>`,
       )
       .join("")}</tbody></table></div>
     ${hint("保留第一行英文表头，用实际数据替换第二行。原样保留的示例不会入账。")}
     <div class="actions">${btn("template", "下载模板（含示例）", "download", "primary")}${btn("templates-all", "全部模板 ZIP", "download")}</div></div>`,
    true,
  );
}
function exportRows() {
  const cols = page === "home" ? homeCols() : columns,
    ls = page === "home" ? R.products : filtered();
  const visible = cols.filter(([t]) => t);
  if (adPeriods.active()) return adPeriods.exportTable(adPeriods.active(), ls, visible);
  const result = [csvRow(visible.map(([t]) => (t === "商品 / SKU" ? "SKU" : t)))];
  for (const row of ls)
    result.push(
      csvRow(
        visible.map(([t, fn, fmt]) => {
          const raw = fn(row);
          if (raw == null) return "";
          if (!fmt || t === "商品 / SKU" || t === "SKU" || t === "状态" || t === "库存状态") return raw;
          const span = document.createElement("template");
          span.innerHTML = fmt(raw, row);
          return span.content.textContent.trim();
        }),
        true,
      ),
    );
  const scope = page === "ads" && R.adViews?.[tab] ? "-" + tab.replace("|", "-") : "";
  download(`Harbor-${store.id}-${titles[page]}${scope}-${R.start}-${R.end}`, result.join("\r\n"));
}
async function inspect(batch, received) {
  const sid = store.id;
  const data = received || (await api(path("preview"), batch));
  if (store.id !== sid) return;
  preview = data;
  const spec = session.specs[data.kind];
  const fields = Object.keys(data.sample[0]);
  const cols = fields.map((k) => [
    k,
    (x) => x[k],
    (v) =>
      [
        "purchase",
        "freight",
        "duty",
        "wfs",
        "storage",
        "amount",
        "price",
        "spend",
        "attributed",
        "net",
        "sales",
      ].includes(k)
        ? usd(v)
        : k === "fee"
          ? num(v / 100) + "%"
          : esc(v),
  ]);
  dialog(
    "确认写入本机",
    `<div class="stack"><h2>${esc(store.name)} · ${data.report?.period ? "广告整段汇总" : spec.label} · ${num(data.count)} 行</h2>
 ${reportFiles.summary(data)}
 ${data.skipped_sample ? hint("已跳过 1 行未修改的模板示例。下方只显示待导入的数据。") : ""}
 ${hint(data.report?.period ? "以下为前 4 行。整段汇总仅用于独立查看，不会计入某一天或重复扣减利润。" : data.report?.analysis ? "相同日期、视图、归因窗口、活动和分组的记录将更新。以下为前 4 行。" : data.report?.report === "links" ? "以下为前 4 行。确认后仅为现有 SKU 建立对应关系。预览有效期 5 分钟。" : "以下为前 4 行。相同主键 " + spec.keys + " 的记录将更新，其他行保留。预览有效期 5 分钟。", "amber")}
 ${table(data.sample, cols, false)}
 ${batch.source === "api" ? hint("试验接口：请对照 Seller Center 核实示例、总量和金额。WFS 仅更新可售数，保留已录入的在途数据。") : ""}
 <form id="commit">${submit(data.report?.replaced ? "确认替换这份汇总" : "确认导入")}</form></div>`,
    true,
  );
}
function profile() {
  dialog(
    "个人账号",
    `<div class="stack"><h2>${esc(session.user.name)} · ${role[session.user.role]}</h2>${offline ? hint("离线演示仅供查看。要使用自己的数据，请启动本地版。") : btn("password", "修改密码", "edit") + btn("logout", "退出登录", "exit")}</div>`,
  );
}
function search() {
  dialog(
    "查找商品",
    `<label class="finder">${icon("search")}<input id="lookup" placeholder="商品名称或 SKU" autocomplete="off"></label><div id="results"></div>`,
  );
  $("#lookup").focus();
  look("");
}
function look(t) {
  const ls = R.products.filter((x) => (x.title + " " + x.sku).toLowerCase().includes(t.toLowerCase()));
  $("#results").innerHTML = ls.length ? ls.slice(0, 12).map(productCell).join("") : noData();
}
function newstore() {
  dialog(
    "新增店铺",
    `<form id="newstore" class="stack">${field("店铺名称", "name", "", "text", 'required maxlength="48"')}${hint("新店铺从空白数据开始。成员需要单独授权。")}${submit("创建店铺")}</form>`,
  );
}
async function action(k, v) {
  if (k.startsWith("report-")) return reportFiles.act(k, v);
  if (k.startsWith("brief-")) return briefing.act(k, v);
  if (k.startsWith("connect-")) return integrations.act(k, v);
  if (k.startsWith("daily-")) return salesBoard.act(k, v);
  if (
    offline &&
    [
      "newuser",
      "password",
      "newstore",
      "coverage",
      "plan",
      "cost",
      "rival",
      "stockedit",
      "user",
      "follow",
      "newtask",
      "task",
    ].includes(k)
  ) {
    return dialog(
      "离线演示",
      hint("此文件只展示模拟数据。要新增成员、跟进任务或修改店铺资料，请启动本地版。"),
    );
  }
  switch (k) {
    case "retry":
      return boot(store?.id);
    case "menu":
      return root.classList.toggle("menu");
    case "close":
      return modal.close();
    case "nav":
      return go(v);
    case "newstore":
      return newstore();
    case "alert":
      return go(...v.split(":"));
    case "detail":
      return detail(v);
    case "family":
      return edit("variants", v);
    case "calculator":
      return calculator(v);
    case "profile":
      return profile();
    case "search":
      return search();
    case "calendar":
      return reportPeriod.open();
    case "metric":
      metric = v;
      return paint();
    case "period":
      waiting = true;
      try {
        return await reportPeriod.preset(v);
      } finally {
        waiting = false;
      }
    case "export":
      return exportRows();
    case "tab":
      tab = v;
      filter = "";
      orderBy = "";
      pageNo = 0;
      return paint();
    case "sort":
      desc = orderBy === +v ? !desc : true;
      orderBy = +v;
      pageNo = 0;
      return renderGrid();
    case "next":
      pageNo++;
      return renderGrid();
    case "prev":
      pageNo--;
      return renderGrid();
    case "newtask":
      return taskDialog();
    case "follow":
      return taskDialog({}, v);
    case "task":
      return taskDialog(R.tasks.find((t) => t.id === +v));
    case "newuser":
      return userDialog();
    case "user":
      return userDialog(session.accounts.find((a) => a.id === +v));
    case "stockedit":
      return edit("stock", v);
    case "cost":
      return edit("costs", v);
    case "rival":
      return edit("rivals", v);
    case "explain":
      return dialog("利润计算口径", explain);
    case "template": {
      const s = session.specs[kind];
      return download("Harbor-" + kind, s.fields + "\n" + s.sample + "\n");
    }
    case "templates-all": {
      const data = Uint8Array.from(atob(session.templateArchive), (c) => c.charCodeAt(0));
      return downloadFile("Harbor-Templates.zip", new Blob([data], { type: "application/zip" }));
    }
    case "example":
      return templateExample();
    case "adsimport":
      kind = "ads";
      return go("data");
    case "coverage":
      return dialog(
        "核对广告覆盖范围",
        `<form id="coverage" class="stack">${hint("确认前请检查已录入所有 SKU 的广告数据。选择撤销时保留明细，只取消完整性标记。", "amber")}${field("开始", "start", R.start, "date", "required")}${field("结束", "end", end, "date", "required")}${select(
          "状态",
          "complete",
          [
            ["yes", "确认已完整录入（含无广告的日期）"],
            ["no", "撤销确认，重新核查"],
          ],
          "yes",
        )}<label class="check"><input type="checkbox" required>我已核对以上范围</label>${submit("更新标记")}</form>`,
      );
    case "plan":
      return dialog(
        "店铺补货参数",
        `<form id="plan" class="stack">${field("交期（生产、运输、清关和入仓天数）", "lead", store.lead, "number", 'required min="1" max="365"')}${field("安全库存天数", "safety", store.safety, "number", 'required min="0" max="180"')}${field("补货周期（天）", "cycle", store.cycle, "number", 'required min="1" max="180"')}${submit("重新计算")}</form>`,
      );
    case "password":
      return dialog(
        "修改登录密码",
        `<form id="password" class="stack">${field("原密码", "old", "", "password", 'required autocomplete="current-password"')}${field("新密码 · 至少 10 个字符", "new", "", "password", 'required minlength="10" autocomplete="new-password"')}${submit("确认修改")}</form>`,
      );
    case "logout":
      await api("logout", {});
      modal.close();
      page = "home";
      days = 14;
      end = null;
      reset();
      auth(false);
      break;
  }
}
async function submitForm(form) {
  if (form.getAttribute("id")?.startsWith("brief-")) return briefing.submitForm(form);
  if (form.getAttribute("id")?.startsWith("connect-")) return integrations.submitForm(form);
  const fd = new FormData(form),
    values = Object.fromEntries(fd);
  if (offline && form.getAttribute("id") !== "period")
    throw Error("演示文件仅支持查看。请运行本地版使用此功能。");
  const post = (k, b = values) => api(path(k), b);
  switch (form.getAttribute("id")) {
    case "setup":
      values.demo = fd.has("demo");
    case "login":
      await api(form.getAttribute("id"), values);
      page = "home";
      reset();
      return boot();
    case "newstore": {
      const s = await api("stores", values);
      salesBoard.clear();
      modal.close();
      page = page === "connections" ? "connections" : "data";
      reset();
      return boot(s.id);
    }
    case "password":
      await api("password", values);
      break;
    case "plan":
      await post("plan");
      modal.close();
      toast("已更新");
      return boot(store.id);
    case "period":
      return reportPeriod.apply(values.start, values.end);
    case "ask": {
      const answer = await integrations.ask(form);
      modelAnswer = answer.answer;
      $(".answer").textContent = modelAnswer;
      return;
    }
    case "coverage":
      await post("coverage", { ...values, complete: values.complete === "yes" });
      break;
    case "savetask":
      await post("tasks");
      break;
    case "account":
      await api("users", { ...values, active: fd.has("active"), stores: fd.getAll("stores") });
      break;
    case "edit": {
      const fields = session.specs[values.kind].fields;
      return inspect({
        kind: values.kind,
        content: fields + "\n" + csvRow(fields.split(",").map((k) => values[k])),
      });
    }
    case "import": {
      return reportFiles.upload(values.csv, form.dataset.kind);
    }
    case "report-match":
      return reportFiles.submitMatch(fd);
    case "sync":
      return inspect({ source: "api", kind: values.kind });
    case "commit": {
      const saved = await post("commit", { token: preview.token });
      if (saved.report_id) {
        modal.close();
        reset();
        page = "ads";
        await load();
        await adPeriods.open(saved.report_id);
        toast("已保存整段广告汇总");
        return;
      }
      if (page === "ads" && preview.kind === "ads") {
        adPeriods.clear();
        tab = preview.report?.analysis ? preview.report.report + "|" + preview.report.window : "";
        filter = "";
        term = "";
        pageNo = 0;
        orderBy = "";
      }
      if (["variants", "products"].includes(preview.kind)) await salesBoard.updateMapping();
      preview = null;
      break;
    }
    default:
      throw Error("未知操作");
  }
  modal.close();
  toast("已保存到本机");
  await load();
}
document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-action]");
  if (!el || waiting) return;
  action(el.dataset.action, el.dataset.v).catch(problem);
});
document.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (waiting) return;
  waiting = true;
  const b = e.target.querySelector("button[type=submit]"),
    prev = b.innerHTML;
  b.disabled = true;
  b.textContent = "处理中…";
  try {
    await submitForm(e.target);
  } catch (err) {
    problem(err);
  } finally {
    b.disabled = false;
    b.innerHTML = prev;
    waiting = false;
  }
});
document.addEventListener("input", (e) => {
  const el = e.target;
  if (el.name === "parent" && el.closest("#edit")) {
    const group = R.matrix.groups.find((g) => g.children.length && g.sku === el.value);
    $("#edit [name=parent_title]").value = group?.title || "";
  }
  if (el.id === "find") {
    term = el.value;
    pageNo = 0;
    renderGrid();
  }
  if (el.id === "lookup") look(el.value);
  if (el.closest("#simulate")) simulate();
});
document.addEventListener("change", (e) => {
  const el = e.target;
  if (el.name === "demo") $("#first").hidden = el.checked;
  if (el.id === "filter") {
    filter = el.value;
    pageNo = 0;
    paint();
  }
  if (el.id === "kind") {
    kind = el.value;
    paint();
  }
  if (el.id === "stores") {
    const id = el.value;
    el.value = store.id;
    if (waiting) return;
    if (id === "new") return newstore();
    salesBoard.clear();
    reset();
    store = session.stores.find((s) => s.id === +id);
    load().catch(problem);
  }
});
document.addEventListener("keydown", (e) => {
  if (
    e.key === "/" &&
    !waiting &&
    !modal.open &&
    R &&
    !["INPUT", "SELECT", "TEXTAREA"].includes(e.target.tagName)
  ) {
    e.preventDefault();
    search();
  }
  if (e.key === "Escape") {
    root.classList.remove("menu");
    if (waiting) e.preventDefault();
  }
});
boot().catch((err) => {
  root.innerHTML = noData(err.message) + btn("retry", "重试", "sync");
});

function calculator(sku) {
  const p = R.products.find((p) => p.sku === sku);
  if (!p?.cost) return;
  dialog(
    "售价与广告试算",
    `<div class="stack"><b>${esc(sku)} · ${esc(p.title)}</b>
 <div id="simulate" data-sku="${esc(sku)}" class="formgrid">
 ${field("假设成交价（美元）", "selling", (p.price / 100).toFixed(2), "number", 'min=".01" step=".01" max="999999" required')}
 ${field("目标利润率 %", "margin", "15", "number", 'min="0" max="100" step=".01" required')}
 ${field("单件退损预留（美元）", "loss", "0", "number", 'min="0" max="999999" step=".01" required')}
 ${field("假设转化率 %", "cvr", "10", "number", 'min="0" max="100" step=".01" required')}</div>
 <div id="math"></div><p>用当前成本版本和假定每单 1 件估算。目标广告费 = 成交价 − 佣金 − 单件固定成本 − 退损预留 − 目标利润。点击成本上限按目标广告费乘以转化率计算。</p>${hint("仅用于情景试算。默认值为示例，不写回价格和广告出价。")}${btn("detail", "返回商品明细", "left", "", sku)}</div>`,
  );
  simulate();
}
function simulate() {
  const el = $("#simulate"),
    out = $("#math");
  if (!el) return;
  const c = R.products.find((p) => p.sku === el.dataset.sku).cost;
  const inputs = $$("#simulate input");
  if (inputs.some((i) => !i.validity.valid)) {
    out.textContent = "请填写有效金额和比例。";
    return;
  }
  const [price, margin, loss, cvr] = inputs.map((i) => Math.round(i.valueAsNumber * 100));
  const gross =
    price -
    Math.round((price * c.fee) / 10000) -
    c.purchase -
    c.freight -
    c.duty -
    c.wfs -
    c.storage -
    loss;
  const spend = gross - Math.ceil((price * margin) / 10000);
  out.innerHTML = `<div class="facts">${[
    ["广告前单件利润", profit(gross)],
    ["保本 ACOS", gross >= 0 ? ratio(gross, price) : "—"],
    ["目标单件广告费", spend >= 0 ? usd(spend) : "—"],
    ["目标 ACOS", spend >= 0 ? ratio(spend, price) : "—"],
    ["最低目标 ROAS", spend > 0 ? (price / spend).toFixed(2) : "—"],
    ["点击成本上限", spend >= 0 ? usd(Math.floor((spend * cvr) / 10000)) : "—"],
  ]
    .map(([l, v]) => `<div><small>${l}</small><b>${v}</b></div>`)
    .join(
      "",
    )}</div>${spend < 0 ? hint(`即使不投广告，每件仍差 ${usd(-spend)} 才能达到目标利润。`, "amber") : ""}`;
}
