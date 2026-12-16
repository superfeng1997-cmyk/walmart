"use strict";

// Independent of the financial period so today's orders stay visible while comparing older periods.
const salesBoard = (() => {
  let state;
  const fresh = () => ({
    sid: null,
    source: "local",
    cache: null,
    open: new Set(),
    search: "",
    include: false,
    sort: "0",
    descending: true,
    live: false,
    busy: false,
    warning: "",
    lastChecked: Date.now(),
    filter: "all",
  });
  function clear() {
    state = fresh();
  }
  clear();
  const data = () => (state.source === "api" ? state.cache : R.matrix);
  const indexes = () => Array.from({ length: 15 }, (_, i) => i + (state.include ? 0 : 1));
  const range = (values, n) => values.slice(state.include ? 0 : 1, (state.include ? 0 : 1) + n);
  function sum(values) {
    return values.some((v) => v == null) ? null : values.reduce((a, b) => a + b, 0);
  }
  function value(units, k) {
    if (k === "week") return sum(range(units, 7));
    if (k === "period") return sum(range(units, 15));
    if (k === "avg") {
      let s = sum(range(units, 15));
      return s === null ? null : s / 15;
    }
    return units[+k];
  }
  function team() {
    const query = state.search.trim().toLocaleLowerCase();
    const match = (p) => (p.sku + " " + p.title).toLocaleLowerCase().includes(query);
    const sort = (p, q) => {
      const a = value(p.units, state.sort),
        b = value(q.units, state.sort);
      if (a == null || b == null) return Number(a == null) - Number(b == null);
      return (a - b) * (state.descending ? -1 : 1);
    };
    return data()
      .groups.filter(
        (p) =>
          (!query || match(p) || p.children.some(match)) &&
          (state.filter === "all" ||
            (state.filter === "group" && p.children.length) ||
            (state.filter === "single" && !p.children.length) ||
            (state.filter === "sold" && p.units[0] > 0) ||
            (state.filter === "zero" && p.units[0] === 0)),
      )
      .sort(sort);
  }
  function dateLabel(d) {
    return dateText(d);
  }
  function head() {
    const d = data(),
      a = d.units,
      l = state.include ? 0 : 1;
    const cards = [
      ["今日销量", a[0], d.dates[0] + " · CT", "bag"],
      ["昨日销量", a[1], d.dates[1], "calendar"],
      [
        "近 7 天销量",
        value(a, "week"),
        dateLabel(d.dates[l + 6]) + " – " + dateLabel(d.dates[l]),
        "chart",
      ],
      ["近 15 天销量", value(a, "period"), "日均 " + num(value(a, "avg")) + " 件", "cube"],
    ];
    return `<div class="daily-cards">${cards.map(([name, v, sub, ic], i) => `<div class="daily-card ${i ? "" : "main-card"}"><div class="row">${name}${i === 0 && d.source === "demo" ? "<span>模拟</span>" : ""}<div class="fill"></div>${icon(ic, 18)}</div><b>${num(v)}<small> 件</small></b><small>${v == null ? (i > 1 ? "缺少部分日期数据" : sub + " · 待同步") : sub}</small></div>`).join("")}</div>`;
  }
  function monthDay(i) {
    const d = data().dates[i],
      weekday = "日一二三四五六"[new Date(d + "T00:00:00Z").getUTCDay()];
    return [dateLabel(d), i === 0 ? "今日" : i === 1 ? "昨日" : "周" + weekday];
  }
  function columns() {
    return [
      ["0", "今日", dateLabel(data().dates[0])],
      ["1", "昨日", dateLabel(data().dates[1])],
      ["week", "近7天", "合计"],
      ["period", "近15天", "合计"],
      ["avg", "日均", "15天"],
      ...indexes()
        .filter((i) => i > 1)
        .map((i) => [String(i), ...monthDay(i)]),
    ];
  }
  function numbers(units, cols) {
    return cols
      .map(([k]) => {
        const v = value(units, k);
        return `<td class="${k === "0" ? "now-col" : k === "week" || k === "period" ? "roll-col" : ""}${v === 0 ? " iszero" : v == null ? " gap-cell" : ""}">${num(v)}</td>`;
      })
      .join("");
  }
  function tableBody(groups, cols) {
    const total = data().units.map((u, i) =>
      u == null ? null : groups.reduce((a, g) => a + g.units[i], 0),
    );
    const summary = `<tr class="sum-row"><td>${state.filter === "all" && !state.search ? "全店合计" : "筛选合计"} <small>${groups.reduce((a, g) => a + (g.children.length || 1), 0)} 个 SKU</small></td>${numbers(total, cols)}</tr>`;
    function row(p, sub = false) {
      const group = !!p.children?.length,
        expanded = group && state.open.has(p.sku);
      const code = esc(p.sku);
      const info = `${thumb(p)}<span class="matrix-name"><b>${esc(p.title)}</b><small>${code}</small></span>`;
      const label = group
        ? `<button class="matrix-namebtn" data-action="daily-toggle" data-v="${code}" aria-expanded="${expanded}" title="${esc(p.title)}">${icon(expanded ? "down" : "right", 14)}${info}<span class="childcount">${p.children.length} 子体</span></button>`
        : p.unknown
          ? `<span class="matrix-namebtn">${info}</span>`
          : `<button class="matrix-namebtn" data-action="detail" data-v="${code}" title="${esc(p.title)}">${sub ? '<span class="twig">└</span>' : ""}${info}</button>`;
      return `<tr class="${group ? "parent-row" : sub ? "sub-row" : "single-row"}${expanded ? " opened" : ""}" ${group ? `data-parent="${code}"` : ""}><td>${label}</td>${numbers(p.units, cols)}</tr>${expanded ? p.children.map((c) => row(c, true)).join("") : ""}`;
    }
    return summary + groups.map((p) => row(p)).join("");
  }
  function tableHtml() {
    const d = data(),
      groups = team(),
      cols = columns();
    if (!groups.length)
      return noData(
        d.groups.length ? "没有符合条件的父体或 SKU" : "暂无销量记录，请先导入商品或读取 API 数据",
      );
    const headers = cols
      .map(([key, t, sub]) => {
        const k = +key,
          at = d.meta[k]?.at;
        const title = Number.isFinite(k)
          ? d.dates[k] + (at ? " · " + localTime(at) + " CT" : d.units[k] == null ? " · 无数据" : "")
          : "按" + t + "排序";
        return `<th scope="col" ${state.sort === key ? `aria-sort="${state.descending ? "descending" : "ascending"}"` : ""} class="${k === 0 ? "now-col" : ""}"><button data-action="daily-sort" data-v="${key}" title="${title}"><span>${t}${state.sort === key ? (state.descending ? "↓" : "↑") : ""}</span><small>${sub}</small></button></th>`;
      })
      .join("");
    return `<table class="unit-matrix"><thead><tr><th scope="col">父体 / 子 SKU</th>${headers}</tr></thead><tbody>${tableBody(groups, cols)}</tbody></table>`;
  }
  function note() {
    const d = data(),
      todayMeta = d.meta[0],
      missing = range(d.units, 15).filter((v) => v == null).length;
    const noMapping = d.groups.filter((p) => !p.children.length).length;
    const messages = [];
    if (state.warning) messages.push(esc(state.warning));
    if (d.source === "api" && d.meta[1]?.at && Date.now() - Date.parse(d.meta[1].at) > 86400000)
      messages.push("历史销量已超过一天未核对，建议更新前 15 天");
    if (d.source === "api" && (!todayMeta?.at || Date.now() - Date.parse(todayMeta.at) > 600000))
      messages.push("今日快照缺失或已超过 10 分钟，请刷新");
    if (missing) messages.push(`近 15 天缺 ${missing} 天记录，缺失日期及受影响的合计显示 —`);
    if (noMapping)
      messages.push(
        `${noMapping} 个 SKU 独立展示${canWrite() && !offline ? " " + link("daily-map", "导入父子体映射") : ""}`,
      );
    if (d.source === "api" && d.groups.some((g) => g.unknown))
      messages.push("部分 SKU 未入目录，请更新商品目录");
    return messages.length ? hint(messages.join(" · "), "amber") : "";
  }
  function status() {
    const d = data(),
      at = d.meta[0]?.at;
    if (d.source === "demo") return "模拟快照 · 美国中部时间";
    if (state.busy) return "正在读取…";
    if (d.source === "local")
      return at ? "本机订单 · 今日最后导入 " + localTime(at) + " CT" : "本机订单 · 非实时";
    return (
      (state.live ? "每 5 分钟刷新" : "API 快照") +
      (at ? " · " + localTime(at) + " CT" : " · 今日尚未读取")
    );
  }
  function panel() {
    const d = data(),
      api = d.source === "api",
      admin = isAdmin() && store.ready;
    return `${head()}<section class="panel daily-panel">
   <div class="board-bar"><h2>每日销量</h2><span class="unitcount">件</span><small>${status()}</small><div class="fill"></div>
    ${
      d.source === "demo"
        ? ""
        : `<select aria-label="销量来源" id="daily-source">${opts(
            [
              ["local", "本机订单"],
              ["api", "Walmart API"],
            ],
            state.source,
          )}</select>`
    }
    ${api && admin ? btn("daily-live", state.live ? "停止实时刷新" : "开启实时刷新", "sync", state.live ? "" : "primary") + btn("daily-history", "更新前15天") : ""}
    ${!offline && !store.demo ? bare("daily-refresh", api && admin ? "刷新今日 API" : "刷新本机数据", "sync") : ""}
    ${page === "home" ? link("nav", "完整日报 →", "daily") : ""}
   </div>
   ${api && !admin ? hint(isAdmin() ? "当前仅显示已缓存的快照。请前往 " + link("nav", "API 与 AI 设置", "connections") + " 连接 Walmart。" : "仅管理员能拉取 API，当前显示最后一次快照。") : ""}
   ${note()}
   <div class="board-tools">
    <label class="finder">${icon("search", 15)}<input type="search" id="daily-search" aria-label="搜索父体或子 SKU" placeholder="父体 / 子 SKU / 名称" value="${esc(state.search)}"></label>
    <select id="daily-filter" aria-label="销量筛选">${opts(
      [
        ["all", "全部商品"],
        ["group", "有父体"],
        ["single", "独立 SKU"],
        ["sold", "今日有销量"],
        ["zero", "今日零销量"],
      ],
      state.filter,
    )}</select>
    <button data-action="daily-all" id="daily-all"></button><div class="fill"></div>
    <label class="check" title="默认统计截至昨日的 15 个完整自然日"><input id="daily-include" type="checkbox" ${state.include ? "checked" : ""}>近 7 / 15 天含今日</label>
    ${btn("daily-export", "导出日报", "download")}
   </div>
   <div class="daily-scroll" tabindex="0" aria-label="父子体销量，左右滚动查看更多日期">${tableHtml()}</div>
   <div class="board-footer"><span id="daily-count"></span><div class="fill"></div><small>${dateLabel(d.dates[state.include ? 14 : 15])} – ${dateLabel(d.dates[state.include ? 0 : 1])} · 近 15 天${state.include ? "含今日" : "不含今日"} · 已扣取消件数</small></div>
  </section>`;
  }
  function labels() {
    if (!$("#daily-count")) return;
    if ($(".daily-date"))
      $(".daily-date").innerHTML = icon("calendar", 15) + " 美国中部时间 · " + data().dates[0];
    let groups = team(),
      parents = groups.filter((g) => g.children.length);
    const all = parents.every((g) => state.open.has(g.sku));
    $("#daily-count").textContent =
      `${parents.length} 个父体 · ${groups.reduce((n, g) => n + (g.children.length || 1), 0)} 个 SKU`;
    $("#daily-all").textContent = all && parents.length ? "全部折叠" : "全部展开";
    $("#daily-all").disabled = !parents.length;
  }
  function view() {
    if (state.sid !== store.id) {
      clear();
      state.sid = store.id;
    }
    return `<div id="sales-board" class="stack ${page === "daily" ? "expanded-board" : ""}">${panel()}</div>`;
  }
  function redraw(full = false, backTop = false) {
    if (!$("#sales-board")) return;
    const search = document.activeElement?.id === "daily-search" ? document.activeElement : null;
    const scroll = $(".daily-scroll"),
      x = scroll.scrollLeft,
      y = scroll.scrollTop;
    if (full) $("#sales-board").innerHTML = panel();
    else scroll.innerHTML = tableHtml();
    labels();
    $(".daily-scroll").scrollTo(x, backTop ? 0 : y);
    if (full && search) {
      const el = $("#daily-search");
      el.focus({ preventScroll: true });
      el.setSelectionRange(search.selectionStart, search.selectionEnd);
    }
  }
  function downloadSheet() {
    const d = data(),
      rows = [],
      idx = indexes();
    const hist = idx.filter((i) => i > 0);
    rows.push(
      csvRow([
        "层级",
        "父体编号",
        "SKU",
        "名称",
        "今日 " + d.dates[0],
        "近7天",
        "近15天",
        "日均",
        ...hist.map((i) => d.dates[i]),
      ]),
    );
    function push(type, code, p) {
      const a = p.units;
      rows.push(
        csvRow(
          [
            type,
            code,
            type === "父体" ? "" : p.sku,
            p.title,
            a[0],
            value(a, "week"),
            value(a, "period"),
            value(a, "avg")?.toFixed(2) ?? "",
            ...hist.map((i) => a[i]),
          ],
          true,
        ),
      );
    }
    for (const p of team()) {
      if (!p.children.length) push("独立", "", p);
      else {
        push("父体", p.sku, p);
        for (const c of p.children) push("子体", p.sku, c);
      }
    }
    download(
      `Harbor-${store.id}-${d.source}-每日销量-${d.dates[0]}-${state.include ? "含今日" : "截至昨日"}`,
      rows.join("\r\n"),
    );
  }

  async function refresh(which = "read") {
    const s = state;
    if (s.busy || offline || store?.id !== s.sid || !R) return;
    const pull = which !== "read" && s.source === "api" && isAdmin() && store.ready;
    const sid = s.sid;
    s.busy = true;
    s.warning = "";
    s.lastChecked = Date.now();
    redraw(true);
    try {
      const payload = pull
        ? await api(sid + "/daily/refresh", { history: which === "history" })
        : await api(sid + "/daily?source=" + s.source);
      if (state !== s || store?.id !== sid) return;
      if (s.source === "api") s.cache = payload;
      else R.matrix = payload;
      session.today = payload.dates[0];
    } catch (err) {
      if (state !== s || store?.id !== sid) return;
      s.warning = (which === "history" ? "历史销量更新失败。" : "读取失败，未更新快照。") + err.message;
      if (which !== "history") s.live = false;
    } finally {
      s.busy = false;
      if (state === s && R) {
        redraw(true);
        if (s.reloadRequested) {
          s.reloadRequested = false;
          await refresh("read");
        }
      }
    }
  }
  async function act(k, v) {
    const s = state;
    if (k === "daily-map") {
      kind = "variants";
      return go("data");
    }
    if (k === "daily-export") return downloadSheet();
    if (k === "daily-sort") {
      s.descending = s.sort !== v || !s.descending;
      s.sort = v;
      return redraw(false, true);
    }
    if (k === "daily-toggle") {
      const old = [...$$("[data-parent]")].find((row) => row.dataset.parent === v);
      const before = old?.getBoundingClientRect().top;
      if (s.open.has(v)) s.open.delete(v);
      else s.open.add(v);
      redraw();
      const after = $$("[data-parent]").find((row) => row.dataset.parent === v);
      if (after && before != null) {
        $(".daily-scroll").scrollTop += after.getBoundingClientRect().top - before;
        after.querySelector("button").focus({ preventScroll: true });
      }
      return;
    }
    if (k === "daily-all") {
      const ps = team().filter((g) => g.children.length),
        fold = ps.every((g) => s.open.has(g.sku));
      ps.forEach((p) => (fold ? s.open.delete(p.sku) : s.open.add(p.sku)));
      return redraw(false, true);
    }
    if (k === "daily-refresh") return refresh("today");
    if (k === "daily-history") return refresh("history");
    if (k === "daily-live") {
      if (s.live) {
        s.live = false;
        return redraw(true);
      }
      if (s.busy) return;
      s.live = true;
      await refresh("today");
      if (s === state && s.live && s.cache?.meta.slice(1).some((m) => !m)) await refresh("history");
    }
  }
  document.addEventListener("click", (e) => {
    const tr = e.target.closest("tr[data-parent]");
    if (tr && !e.target.closest("button") && !waiting)
      act("daily-toggle", tr.dataset.parent).catch(problem);
  });
  document.addEventListener("input", (e) => {
    if (e.target.id === "daily-search") {
      state.search = e.target.value;
      const word = state.search.trim().toLowerCase();
      if (word)
        for (const g of team()) {
          if (
            !(g.sku + " " + g.title).toLowerCase().includes(word) &&
            g.children.some((c) => (c.sku + " " + c.title).toLowerCase().includes(word))
          )
            state.open.add(g.sku);
        }
      redraw(false, true);
    }
  });
  document.addEventListener("change", (e) => {
    const el = e.target;
    if (el.id === "daily-filter") {
      state.filter = el.value;
      redraw(false, true);
    }
    if (el.id === "daily-include") {
      state.include = el.checked;
      if (state.include && state.sort === "15") state.sort = "0";
      redraw(true);
    }
    if (el.id === "daily-source") {
      if (state.busy) {
        el.value = state.source;
        return;
      }
      state.source = el.value;
      state.live = false;
      if (state.source === "api" && !state.cache) {
        // Do not show local quantities under an API label, even while loading.
        state.cache = {
          source: "api",
          units: Array(16).fill(null),
          meta: Array(16).fill(null),
          dates: R.matrix.dates,
          groups: [],
        };
      }
      refresh();
    }
  });
  function tick() {
    if (
      offline ||
      document.hidden ||
      !R ||
      !$("#sales-board") ||
      waiting ||
      modal.open ||
      state.busy ||
      store?.id !== state.sid
    )
      return;
    const now = new Date().toLocaleDateString("sv-SE", { timeZone: "America/Chicago" });
    const past = Date.now() - state.lastChecked;
    if (data().dates[0] !== now && past > 15000) {
      state.cache = null;
      state.warning = "";
      const empty = {
        source: state.source,
        dates: Array.from({ length: 16 }, (_, i) => dateOff(now, -i)),
        groups: [],
        units: Array(16).fill(null),
        meta: Array(16).fill(null),
      };
      if (state.source === "api") state.cache = empty;
      else R.matrix = empty;
      const current = state;
      refresh(state.live ? "today" : "read").then(() => {
        if (state === current && state.live && !state.warning) refresh("history");
      });
    } else if (state.live && past >= 300000) refresh("today");
    else if (!state.live && past >= 60000 && !state.warning) refresh();
  }
  setInterval(tick, 15000);
  document.addEventListener("visibilitychange", tick);
  async function updateMapping() {
    if (state.sid === store?.id && state.source === "api") {
      if (state.busy) {
        state.reloadRequested = true;
        return;
      }
      await refresh("read");
    }
  }
  return { clear, view, labels, act, updateMapping };
})();
