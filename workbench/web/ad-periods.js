"use strict";

// A source with no Date is one report for a whole interval. It never supplies daily figures.
const adPeriods = (() => {
  let selected = null,
    group = "rows",
    revision = 0;
  const active = () => (page === "ads" && selected?.shop === store ? selected.data : null);
  const range = (m) => (m.all_time ? "全部时间" : m.start ? m.start + " 至 " + m.end : "日期待核实");
  const label = (m) =>
    m.title + " · " + range(m) + " · 归因" + (m.window === "未注明" ? "未注明" : " " + m.window);
  function form(result) {
    const f = result.mapping;
    const mode =
      f.item != null || f.sku != null
        ? f.term != null
          ? "itemKeyword"
          : "adItem"
        : f.term != null
          ? "keyword"
          : f.group != null
            ? "adGroup"
            : "campaign";
    return `<div class="range-import stack">
      <div class="row wrap"><strong>${esc(session.adReports[mode][0])}</strong>${pill("整段汇总", "blue")}<small>${result.fields.length} 列</small></div>
      <p>未检测到 Date 列。请选择在广告后台下载时使用的时间范围。文件名中的时间仅表示生成时间。</p>
      <div class="formgrid">
      ${select(
        "报表时间范围",
        "ad_range",
        [
          ["all", "全部时间"],
          ["custom", "自定义起止日期"],
          ["unknown", "日期待核实"],
        ],
        "all",
      )}
      ${select("归因窗口", "ad_window", [["", "沿用原表 · 未注明则保留未知"], ...[1, 3, 7, 14, 28, 30].map((n) => [n, n + " 天"])], "")}
      </div>
      <div id="ad-dates" hidden>
        <div class="formgrid">${field("开始日期", "period_start", "", "date", `min="2000-01-01" max="${session.today}"`)}
        ${field("结束日期", "period_end", "", "date", `min="2000-01-01" max="${session.today}"`)}</div>
        ${link("report-copy-period", "使用当前报表日期 · " + R.start + " 至 " + R.end)}
      </div>
      <small>${mode === "itemKeyword" ? "保留搜索词、投放词和匹配方式，按 Item Id 关联商品表中的 SKU。" : "保留本店商品对照，后续可用于匹配关键词报表。"}整段数据单独查看，不会按天摊入利润。</small>
    </div>`;
  }
  function values(data) {
    const choice = data.get("ad_range");
    if (!choice || data.get("map_day")) return {};
    const custom = choice === "custom";
    if (custom && (!data.get("period_start") || !data.get("period_end")))
      throw Error("请填写原报表的开始和结束日期。");
    return {
      all_time: choice === "all",
      dates_unknown: choice === "unknown",
      period_start: custom ? data.get("period_start") : "",
      period_end: custom ? data.get("period_end") : "",
      attribution_days: data.get("ad_window") || "",
    };
  }
  function summary(m, amounts) {
    return `<div class="report-summary stack"><div class="row wrap"><h2>${esc(m.title)}</h2>${pill("整段汇总", "blue")}${pill(range(m), "purple")}</div>
    <p>${num(m.raw)} 行${m.sku_count ? " · " + num(m.sku_count) + " 个推广商品" : ""}${m.search_count ? " · " + num(m.search_count) + " 个不同搜索词" : ""} · 归因窗口 ${esc(m.window)}<br>归因列　${esc(m.sales_column)}</p>
    ${amounts}
    <small>${m.impressions != null ? "曝光 " + num(m.impressions) + "　" : ""}${m.orders != null ? "订单 " + num(m.orders) + "　" : ""}${m.units != null ? "销量 " + num(m.units) + "　" : ""}${m.new_items ? "新增 " + num(m.new_items) + " 个广告商品对应关系。" : ""}</small>
    ${m.unmatched ? hint(`${m.unmatched} 个 Item Id 暂无 SKU，先按 Item Id 展示。上传商品广告表后可自动匹配。`) : ""}
    ${m.replaced ? hint(`本店已有相同范围、类型和归因窗口的 ${num(m.replaced)} 行汇总。确认后会替换这一份，其他报表保持不变。`, "amber") : ""}
    </div>`;
  }
  function chooser() {
    const data = R.adPeriods || [];
    const sel = active();
    if (!data.length) return "";
    return `<div class="panel ad-scope">
      <div><b>整段汇总</b><small>${num(data.length)} 份 · 分开统计</small></div>
      <select aria-label="选择已导入的整段广告报表" id="ad-archive">${opts(
        data.map((m) => [m.id, label(m) + (m.all_time || m.start ? "" : " · #" + m.id)]),
        sel?.id || data[0].id,
      )}</select>
      <div class="actions">${btn("report-archive", "查看汇总", "right", "primary")}${sel ? btn("report-close-archive", "返回按日明细", "calendar") : ""}</div>
    </div>`;
  }
  function clearGrid() {
    filter = term = orderBy = "";
    pageNo = 0;
    desc = true;
  }
  function clear() {
    selected = null;
    group = "rows";
    revision++;
  }
  async function open(id) {
    const shop = store,
      req = ++revision;
    if (!R.adPeriods?.some((m) => String(m.id) === String(id))) throw Error("请重新选择报表。");
    const data = offline ? offline.period(id) : await api(path("ad-periods/" + Number(id)));
    if (store !== shop || page !== "ads" || req !== revision) return;
    selected = { shop, data };
    group = "rows";
    tab = "";
    clearGrid();
    paint();
  }
  function act(k) {
    if (k === "report-copy-period") {
      const f = $("#report-match");
      f.elements.period_start.value = R.start;
      f.elements.period_end.value = R.end;
    }
    if (k === "report-archive") return open($("#ad-archive").value);
    if (k === "report-close-archive") {
      clear();
      clearGrid();
      paint();
    }
  }
  document.addEventListener("change", ({ target }) => {
    if (target.name === "ad_range") {
      const custom = target.value === "custom";
      $("#ad-dates").hidden = !custom;
      for (const f of $$("#ad-dates input")) f.required = custom;
    }
    if (target.id === "ad-dimension") {
      group = target.value;
      clearGrid();
      paint();
    }
  });
  const counts = ["impressions", "clicks", "spend", "attributed", "orders", "units", "cart", "views"];
  function aggregate(data) {
    if (group === "rows") return data;
    const by = new Map();
    for (const r of data) {
      const key = group === "item" ? r.item || r.sku : r[group] || "—";
      if (!by.has(key)) {
        const a = { [group]: key, records: 0 };
        if (group === "item") Object.assign(a, { item: r.item, sku: r.sku, title: r.title });
        if (group === "campaign") a.campaign_name = r.campaign_name;
        for (const k of counts) a[k] = 0;
        by.set(key, a);
      }
      const a = by.get(key);
      a.records++;
      for (const k of counts) a[k] = a[k] == null || r[k] == null ? null : a[k] + r[k];
    }
    return [...by.values()].sort((a, b) => b.spend - a.spend);
  }
  function overview(m) {
    return stats([
      [
        "广告花费",
        usd(m.spend),
        "点击 " + num(m.clicks) + " · CPC " + usd(m.clicks ? m.spend / m.clicks : null),
      ],
      [
        "归因销售额",
        usd(m.attributed),
        "ACOS " +
          ratio(m.spend, m.attributed) +
          " · ROAS " +
          num(m.spend ? m.attributed / m.spend : null),
      ],
      ["曝光", num(m.impressions), "CTR " + ratio(m.clicks, m.impressions)],
      ["广告订单", num(m.orders), "销量 " + num(m.units) + " · 转化率 " + ratio(m.orders, m.clicks)],
    ]);
  }
  function view(m) {
    const dims = [
      ["rows", "原表明细"],
      ["item", "按商品"],
      ["campaign", "按活动"],
      ["search", "按搜索词"],
      ["term", "按投放词"],
      ["match", "按匹配方式"],
    ].filter(([k]) => k === "rows" || m.rows.some((r) => r[k] || (k === "item" && r.sku)));
    const extra = `<select aria-label="汇总方式" id="ad-dimension">${opts(dims, group)}</select>`;
    const visible = (k) => (group === "rows" || group === k) && dims.some(([v]) => v === k);
    const cols = [
      ...(visible("search") ? [["搜索词", (p) => p.search]] : []),
      ...(visible("term") ? [["投放词", (p) => p.term]] : []),
      ...(visible("match") ? [["匹配", (p) => p.match]] : []),
      ...(visible("item")
        ? [
            ["SKU", (p) => p.sku || "—"],
            ["Item Id", (p) => p.item],
          ]
        : []),
      ...(visible("campaign") ? [["活动", (p) => p.campaign_name || p.campaign]] : []),
      ...(group !== "rows" ? [["明细数", (p) => p.records, num]] : []),
      moneyCol("花费", "spend"),
      moneyCol("归因销售", "attributed"),
      ["ACOS", (p) => (p.attributed ? p.spend / p.attributed : null), (v) => ratio(v, 1)],
      ["ROAS", (p) => (p.spend ? p.attributed / p.spend : null), num],
      ["曝光", (p) => p.impressions, num],
      ["点击", (p) => p.clicks, num],
      ["CTR", (p) => (p.impressions ? p.clicks / p.impressions : null), (v) => ratio(v, 1)],
      ["CPC", (p) => (p.clicks ? p.spend / p.clicks : null), usdColumn],
      ["订单", (p) => p.orders, num],
      ["销量", (p) => p.units, num],
      ["转化率", (p) => (p.clicks && p.orders != null ? p.orders / p.clicks : null), (v) => ratio(v, 1)],
      ["加购", (p) => p.cart, num],
      ["详情浏览", (p) => p.views, num],
      ...(visible("campaign") ? [["活动 ID", (p) => p.campaign]] : []),
      ...(group === "rows"
        ? [
            ["广告组", (p) => p.group_name || p.group],
            ["广告组 ID", (p) => p.group],
          ]
        : []),
      ...(visible("item") ? [["商品名称", (p) => p.title]] : []),
    ];
    return (
      reportFiles.intro() +
      chooser() +
      hint(
        `<b>${esc(label(m))}</b>　${num(m.raw)} 行${m.search_count ? " · " + num(m.search_count) + " 个不同搜索词" : ""}。本表不参与逐日利润，也不与其他广告表相加。`,
      ) +
      (m.unmatched
        ? hint(`${num(m.unmatched)} 个 Item Id 待匹配。可先导入 Item Performance，再查看本表。`, "amber")
        : "") +
      overview(m) +
      grid(
        aggregate(m.rows),
        cols,
        [
          ["waste", "高点击无归因", waste],
          ["high", "ACOS 超 40%", (r) => r.attributed > 0 && r.spend / r.attributed > 0.4],
        ],
        extra,
      )
    );
  }
  const usdColumn = (v) => usd(v);
  function exportTable(m, data, cols) {
    const lines = [csvRow(["报表", "时间范围", "归因窗口", ...cols.map((c) => c[0])])];
    for (const r of data) {
      lines.push(
        csvRow(
          [
            m.title,
            range(m),
            m.window,
            ...cols.map(([k, get, fmt]) => {
              const v = get(r);
              if (v == null) return "";
              if (["花费", "归因销售", "CPC"].includes(k)) return (v / 100).toFixed(2);
              if (["CTR", "转化率", "ACOS"].includes(k)) return (v * 100).toFixed(2) + "%";
              return k === "ROAS" ? v.toFixed(3) : v;
            }),
          ],
          true,
        ),
      );
    }
    download(`Harbor-${store.id}-${m.title}-${range(m)}-${m.window}-${group}`, lines.join("\r\n"));
  }
  return {
    active,
    range,
    label,
    form,
    values,
    summary,
    chooser,
    open,
    clear,
    act,
    view,
    overview,
    exportTable,
  };
})();
