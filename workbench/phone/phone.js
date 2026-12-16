"use strict";

(() => {
  const U = phoneUI,
    $ = (selector) => document.querySelector(selector);
  const root = $("#phone"),
    sheet = $("#sheet"),
    notice = $("#notice");
  function readTicket() {
    const code = /^#pair=([a-zA-Z0-9_-]{43})$/.exec(location.hash)?.[1] || "";
    if (location.hash || location.search) history.replaceState(null, "", "/");
    return code;
  }
  let ticket = readTicket();
  let state = {},
    timer;
  const stale = Symbol("stale");
  function notify(message) {
    clearTimeout(timer);
    notice.textContent = message;
    timer = setTimeout(() => (notice.textContent = ""), 4400);
  }
  function close() {
    sheet.close();
    sheet.replaceChildren();
  }
  function panel(title, body) {
    sheet.innerHTML = `<div class="row caption"><h2>${title}</h2>${U.round("close", "close", "关闭")}</div>${body}`;
    if (!sheet.open) sheet.showModal();
  }
  function reset(body) {
    close();
    document.body.classList.remove("hidden");
    state = {};
    notify("");
    root.innerHTML = body;
    window.scrollTo(0, 0);
  }
  function disconnected(error) {
    if (error === stale) return;
    if (error.status === 401) reset(U.pairing(false, "绑定已到期或已解除，请重新配对。"));
    else reset(U.unavailable(error.message));
  }
  function errorMessage(err) {
    if (err === stale) return;
    if (err.status === 401) disconnected(err);
    else notify(err.message);
  }
  async function request(S, path, body, timeout = 25000) {
    const aborter = new AbortController(),
      id = setTimeout(() => aborter.abort(), timeout);
    try {
      const response = await fetch("/m/" + path, {
        credentials: "same-origin",
        cache: "no-store",
        redirect: "error",
        signal: aborter.signal,
        ...(body === undefined
          ? {}
          : {
              method: "POST",
              body: JSON.stringify(body),
              headers: { "Content-Type": "application/json", "X-Harbor-Phone": "1" },
            }),
      });
      const result = await response.json();
      if (!response.ok) {
        const msg = typeof result.detail === "string" ? result.detail : "操作未完成，请重试。";
        throw Object.assign(Error(msg), { status: response.status });
      }
      return result;
    } catch (e) {
      if (e.status) throw e;
      throw Error(
        aborter.signal.aborted
          ? "连接超时，请稍后重试。"
          : "无法连接电脑，请检查私有网络和工作台。",
      );
    } finally {
      clearTimeout(id);
      if (state !== S) throw stale;
    }
  }
  function paint(S, top = false) {
    if (S !== state) return;
    root.innerHTML = U.render(S);
    if (top) window.scrollTo(0, 0);
  }
  function redrawList(S) {
    const prev = $(".table")?.scrollLeft;
    $("#list").innerHTML = U.list(S);
    if (prev && $(".table")) $(".table").scrollLeft = prev;
  }
  function clearChat(S) {
    S.thread = null;
    S.draft = "";
    S.memories = new Set();
    S.samples = [];
  }
  function resetFilter(S) {
    S.search = "";
    S.limit = 30;
    S.risk = "all";
    S.open = new Set();
    S.folded = new Set();
  }
  async function enter(options = {}, given) {
    close();
    const S = (state = {
      tab: options.tab || "home",
      days: options.days || 14,
      end: options.end || "",
      mode: options.mode || "ops",
      index: 0,
      dimension: "detail",
      api: options.api,
      checked: 0,
    });
    resetFilter(S);
    clearChat(S);
    root.innerHTML = `<main class="center">${logo}<h2>正在读取店铺…</h2></main>`;
    try {
      S.session = given || (await request(S, "session"));
      S.shop = S.session.stores.find((s) => s.id === options.id) || S.session.stores[0];
      if (!S.shop) throw Error("此手机没有可见店铺，请重新绑定。");
      S.range = new URLSearchParams({ days: S.days, end: S.end }).toString();
      S.R = await request(S, S.shop.id + "/overview?" + S.range);
      S.matrix = S.R.matrix;
      S.api = S.shop.live && (S.api ?? true);
      if (S.tab === "ads" || (S.tab === "ai" && S.mode === "ads")) {
        await loadAds(S, 0, options.dimension, options.source);
        if (S.tab === "ai") {
          const row =
            options.sample &&
            S.analysis?.items.find((r) => JSON.stringify(r.key) === options.sample);
          if (!options.sample || row) chooseSamples(S, row?.id);
        }
      }
      paint(S, true);
      autoRefresh(S);
    } catch (e) {
      if (e.status === 401 && !S.session && !options.id) reset(U.pairing(false));
      else disconnected(e);
    }
  }
  const current = (S) => ({
    id: S.shop.id,
    days: S.days,
    end: S.end,
    tab: S.tab,
    mode: S.mode,
    api: S.api,
    dimension: S.dimension,
    source: sourceKey(S.A?.sources[S.index]),
    sample: S.samples.length === 1 ? JSON.stringify(S.samples[0].key) : null,
  });
  async function refreshSales(S, history = false) {
    if (!S.api || S.fetching) return;
    S.fetching = history ? "history" : "today";
    S.liveWarning = "";
    if (!history) S.checked = Date.now();
    function livePanel() {
      if (S !== state || !$("#live")) return;
      if (S.tab === "home") $("#live").innerHTML = U.liveCard(S);
      else {
        const oldLeft = $(".table")?.scrollLeft,
          focused = document.activeElement === $("#search"),
          pos = $("#search")?.selectionStart;
        paint(S);
        if (oldLeft && $(".table")) $(".table").scrollLeft = oldLeft;
        if (focused) {
          $("#search").focus({ preventScroll: true });
          $("#search").setSelectionRange(pos, pos);
        }
      }
    }
    livePanel();
    try {
      const result = await request(S, S.shop.id + "/live", { history }, 150000);
      if (result.matrix.dates[0] !== S.R.today) return enter(current(S));
      if (S.api) {
        S.matrix = result.matrix;
        S.liveWarning = result.warning;
      }
    } catch (e) {
      if (e.status === 401) return disconnected(e);
      if (e !== stale) S.liveWarning = e.message;
    } finally {
      S.fetching = false;
      livePanel();
    }
    if (
      !history &&
      S === state &&
      !document.hidden &&
      ["home", "daily"].includes(S.tab) &&
      !S.liveWarning &&
      S.matrix.source === "api" &&
      S.matrix.meta.slice(1).some((m) => !m)
    ) {
      await refreshSales(S, true);
    }
  }
  function autoRefresh(S) {
    if (
      S === state &&
      S.api &&
      !document.hidden &&
      ["home", "daily"].includes(S.tab) &&
      Date.now() - S.checked >= 300000
    )
      refreshSales(S);
  }
  function chooseSamples(S, id = "") {
    clearChat(S);
    if (!S.analysis) return;
    S.samples =
      id === ""
        ? S.analysis.items.slice(0, 12)
        : S.analysis.items.filter((r) => r.id === Number(id));
    if (S.R.model?.provider === "ollama") S.memories = new Set(S.A.memory.map((r) => r.id));
  }
  const sourceKey = (s) => (s ? JSON.stringify([s.scope, s.level, s.window, s.report_id]) : null);
  async function loadAds(S, index = 0, dimension = "detail", previous = null) {
    const data = S.A || (await request(S, S.shop.id + "/ads?" + S.range));
    if (previous)
      index = Math.max(
        0,
        data.sources.findIndex((s) => sourceKey(s) === previous),
      );
    const source = data.sources[index];
    if (S.R.revision !== data.revision) throw Error("店铺数据已变化，请刷新。");
    if (source && !source.rows) {
      const snapshot = await request(S, S.shop.id + "/period/" + source.report_id);
      if (snapshot.revision !== data.revision) throw Error("报表已更新，请刷新。");
      source.rows = snapshot.rows;
    }
    if (S !== state) throw stale;
    if (source && !adMetrics.dimensions(source.rows).includes(dimension)) dimension = "detail";
    S.R.model = data.model;
    S.A = data;
    S.index = index;
    S.dimension = dimension;
    S.analysis = source ? adMetrics.analyze(source.rows, dimension, data.goals) : null;
    clearChat(S);
  }
  async function navigate(S, tab, options = {}) {
    if (S.busy) return;
    if (S.tab === tab && !options.mode) return;
    S.busy = true;
    close();
    const mode = options.mode || S.mode;
    try {
      if ((tab === "ads" || (tab === "ai" && mode === "ads")) && !S.A) {
        $("#content").innerHTML = U.empty("正在读取广告…", "", "ads");
        await loadAds(S);
      }
      if (S !== state) throw stale;
      if (S.tab === "ai" || tab === "ai") clearChat(S);
      if (tab === "ai") {
        S.mode = mode;
        if (mode === "ads") chooseSamples(S, options.id);
      }
      resetFilter(S);
      S.tab = tab;
      if (options.attention) S.risk = "attention";
      paint(S, true);
      autoRefresh(S);
    } catch (e) {
      if (S === state) paint(S);
      errorMessage(e);
    } finally {
      S.busy = false;
    }
  }
  async function send(S) {
    if (S.busy) return;
    close();
    const model = S.R.model;
    const selection = S.mode === "ads" ? S.A.sources[S.index] : null;
    const body = {
      end: S.R.end,
      days: S.R.days,
      revision: S.R.revision,
      grant: model.grant,
      question: S.draft.trim(),
      conversation: S.thread,
      confirm_cloud: model.provider !== "ollama",
      selection: selection
        ? {
            scope: selection.scope,
            level: selection.level,
            window: selection.window,
            report_id: selection.report_id || 0,
            dimension: S.dimension,
            keys: S.samples.map((r) => r.key),
            memory_ids: Array.from(S.memories),
            ...S.A.goals,
          }
        : null,
    };
    S.busy = true;
    $("#ask button").textContent = "分析中…";
    $("#content").setAttribute("inert", "");
    try {
      const result = await request(S, S.shop.id + "/chat", body, 180000);
      S.thread = result.conversation;
      S.draft = "";
    } catch (e) {
      if (e.status === 403 && S === state) {
        clearChat(S);
        S.A = null;
        S.R.model = null;
      }
      errorMessage(e);
    } finally {
      S.busy = false;
      if (S === state) {
        paint(S);
        ($(".answer:last-child") || $("#ask"))?.scrollIntoView({ block: "start" });
      }
    }
  }
  async function unbind(S) {
    try {
      await request(S, "unbind", {});
      reset(U.pairing(false, "此手机已解绑。"));
    } catch (e) {
      close();
      errorMessage(e);
    }
  }
  async function bind(S) {
    const code = ticket || $("#pin").value.trim();
    if (S.busy) return;
    S.busy = true;
    $("#pair button").disabled = true;
    try {
      await request(S, "pair", { code });
      ticket = "";
      await enter();
    } catch (e) {
      if (e !== stale) {
        if (e.status === 400) ticket = "";
        reset(U.pairing(Boolean(ticket), e.message));
      }
    }
  }

  document.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-do]");
    if (!btn) return;
    const { do: k, v } = btn.dataset,
      S = state;
    switch (k) {
      case "close":
        return close();
      case "cancel-pair":
        ticket = "";
        return enter();
      case "retry":
        return enter();
      case "settings":
        return panel("本机设置", U.settings(S));
      case "unbind":
        return panel(
          "解绑此手机？",
          `<p>这将清除本机的查看和 AI 权限。再次使用时需要在电脑上重新配对。</p>${U.action("confirm-unbind", "确认解绑", "danger")}`,
        );
      case "confirm-unbind":
        return unbind(S);
      case "refresh":
        return enter(current(S));
      case "tab":
        return navigate(S, v);
      case "attention":
        return navigate(S, "stock", { attention: true });
      case "ops":
        return navigate(S, "ai", { mode: "ops" });
      case "mode":
        if (v !== S.mode) navigate(S, "ai", { mode: v });
        return;
      case "ad-chat":
        return navigate(S, "ai", { mode: "ads", id: v });
      case "source":
        if (S.fetching) return notify("正在更新，请稍候。");
        S.api = !S.api;
        S.liveWarning = "";
        if (S.api) return refreshSales(S);
        S.matrix = S.R.matrix;
        return paint(S);
      case "history":
        return refreshSales(S, true);
      case "range":
        return panel("报表日期", U.dateForm(S));
      case "preset":
        return enter({ ...current(S), days: Number(v), end: "" });
      case "group": {
        const p = S.matrix.groups[Number(v)];
        const toggled = S.search.trim() ? S.folded : S.open;
        if (toggled.has(p.sku)) toggled.delete(p.sku);
        else toggled.add(p.sku);
        return redrawList(S);
      }
      case "sku":
        return panel("单品销量", U.sku(S, v));
      case "more":
        S.limit += 30;
        return redrawList(S);
      case "new":
        S.thread = null;
        S.draft = "";
        return paint(S, true);
      case "hint":
        S.draft = $("#question").value = U.queryHints[S.mode][Number(v)];
        $("#question").focus();
        return;
      case "send":
        return send(S);
    }
  });
  document.addEventListener("input", (e) => {
    const S = state;
    if (e.target.id === "search") {
      S.search = e.target.value;
      S.folded.clear();
      S.limit = 30;
      redrawList(S);
    } else if (e.target.id === "question") S.draft = e.target.value;
  });
  document.addEventListener("change", async (e) => {
    const S = state,
      el = e.target;
    if (el.id === "shops")
      return enter({ id: Number(el.value), end: S.end, days: S.days, tab: S.tab });
    if (el.id === "stock-filter") {
      S.risk = el.value;
      S.limit = 30;
      return redrawList(S);
    }
    if (el.id === "sources" || el.id === "dimension") {
      if (S.busy) return;
      S.busy = true;
      $("#content").setAttribute("inert", "");
      try {
        if (el.id === "sources") await loadAds(S, Number(el.value));
        else await loadAds(S, S.index, el.value);
        resetFilter(S);
      } catch (err) {
        errorMessage(err);
      } finally {
        S.busy = false;
        paint(S);
      }
    }
    if (el.name === "memory" && !S.thread) {
      if (el.checked) S.memories.add(el.value);
      else S.memories.delete(el.value);
      el.closest("details").querySelector("summary").textContent =
        "本店广告记忆 · " + S.memories.size + " 条已选";
    }
  });
  document.addEventListener("submit", (e) => {
    e.preventDefault();
    const S = state;
    switch (e.target.id) {
      case "pair":
        return bind(S);
      case "dates": {
        const data = new FormData(e.target),
          start = data.get("start"),
          end = data.get("end");
        const days = 1 + (Date.parse(end) - Date.parse(start)) / 86400000;
        if (!Number.isInteger(days) || days < 1 || days > 90) {
          $("#date-error").textContent = "结束日期不能早于开始日期，最多选择 90 天。";
          return;
        }
        return enter({ ...current(S), days, end });
      }
      case "ask":
        S.draft = $("#question").value;
        if (!S.draft.trim()) return notify("请先输入问题。");
        if (S.R.model.provider !== "ollama") return panel("确认发送到云端？", U.disclosure(S));
        return send(S);
    }
  });

  // Revalidate on return from the background, including browser back/forward cache restores.
  async function verify() {
    const S = state;
    if (document.hidden || !S.R || S.verifying) return;
    S.verifying = true;
    try {
      const session = await request(S, "session", undefined, 15000);
      if (session.today !== S.R.today || JSON.stringify(S.session) !== JSON.stringify(session)) {
        return enter(current(S), session);
      }
      autoRefresh(S);
    } catch (e) {
      disconnected(e);
    } finally {
      S.verifying = false;
      if (!document.hidden) document.body.classList.remove("hidden");
    }
  }
  function visibility() {
    if (document.hidden && state.R) document.body.classList.add("hidden");
    else if (state.R) verify();
    else document.body.classList.remove("hidden");
  }
  document.addEventListener("visibilitychange", visibility);
  window.addEventListener("hashchange", () => {
    const next = readTicket();
    if (next) {
      ticket = next;
      reset(U.pairing(true));
    }
  });
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) visibility();
  });
  setInterval(verify, 30000);
  if (ticket) reset(U.pairing(true));
  else enter();
})();
