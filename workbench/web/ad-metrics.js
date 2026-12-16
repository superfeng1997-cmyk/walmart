"use strict";

// One deterministic set of calculations for the standalone file and local app.
// Currency is stored in cents. The ACOS target is in basis points.
const adMetrics = (() => {
  const labels = {
    zero: ["高点击无归因", "red", "核查转化"],
    high: ["ACOS 超标", "orange", "复核成本"],
    check: ["数据待查", "purple", "核对记录"],
    good: ["ACOS 达标", "green", "验证潜力"],
    low: ["样本不足", "grey", "继续观察"],
    idle: ["无花费", "grey", "核对投放"],
  };
  const dims = {
    detail: "投放明细",
    sku: "推广商品",
    campaign: "广告活动",
    term: "投放词 / 分组",
    search: "搜索词",
  };
  const detailKeys = ["sku", "item", "campaign", "group", "term", "search", "match"];
  const optional = ["impressions", "orders"];
  function dimensions(rows) {
    return Object.keys(dims).filter(
      (k) =>
        k === "detail" ||
        rows.some((r) => {
          if (k === "term" && ["商品投放", "活动汇总", "广告组汇总"].includes(r.term)) return false;
          return r[k] || (k === "sku" && r.item);
        }),
    );
  }
  function keyFor(r, dimension) {
    if (dimension === "detail") return detailKeys.map((k) => r[k] || "");
    if (dimension === "sku") return [r.sku || "", r.sku ? "" : r.item || ""];
    return [r[dimension] || ""];
  }
  function blank() {
    return { clicks: 0, spend: 0, attributed: 0, impressions: 0, orders: 0 };
  }
  function add(to, r) {
    for (const k of ["spend", "attributed", "clicks"]) to[k] += r[k];
    for (const k of optional) to[k] = to[k] == null || r[k] == null ? null : to[k] + r[k];
  }
  function rates(r) {
    r.cpc = r.clicks ? r.spend / r.clicks : null;
    r.acos = r.attributed ? r.spend / r.attributed : null;
    r.roas = r.spend ? r.attributed / r.spend : null;
    r.ctr = r.impressions ? r.clicks / r.impressions : null;
    r.cvr = r.clicks && r.orders != null ? r.orders / r.clicks : null;
  }
  function status(r, goals) {
    if (!r.key.some(Boolean)) return "check";
    if ((!r.attributed && r.orders > 0) || (r.clicks > 0 && r.impressions === 0)) return "check";
    if (!r.spend) return r.attributed ? "check" : "idle";
    if (!r.clicks) return "check";
    if (r.clicks < goals.min_clicks) return "low";
    if (!r.attributed) return "zero";
    return r.spend * 10000 > r.attributed * goals.target_bp ? "high" : "good";
  }
  function describe(r, d) {
    if (d !== "detail") {
      const name = r.key[0] || (d === "sku" && r.key[1] ? "Item " + r.key[1] : "未注明" + dims[d]);
      return [name, r.count + " 条投放明细"];
    }
    const [sku, item, campaign, group, word, search, match] = r.key;
    const target = sku || (item ? "Item " + item : "");
    const name =
      search || (!["商品投放", "活动汇总"].includes(word) && word) || target || group || campaign;
    const context = [campaign, group, target, word, match].filter((x) => x && x !== name);
    return [name, context.join(" · ") || r.count + " 条记录"];
  }
  // One group belongs to exactly one class. Never sum records from multiple files.
  function analyze(rows, dimension, goals) {
    const groups = new Map(),
      total = blank(),
      categories = {};
    const order = Object.keys(labels);
    for (const k of order) categories[k] = { count: 0, spend: 0 };
    for (const r of rows) {
      const key = keyFor(r, dimension),
        id = JSON.stringify(key);
      let row = groups.get(id);
      if (!row) {
        row = { key, ...blank(), count: 0, sku: r.sku || "" };
        groups.set(id, row);
      }
      if (r.sku !== row.sku) row.sku = "";
      row.count++;
      add(row, r);
      add(total, r);
    }
    rates(total);
    const items = Array.from(groups.values());
    for (const r of items) {
      rates(r);
      [r.title, r.context] = describe(r, dimension);
      r.kind = status(r, goals);
      categories[r.kind].count++;
      categories[r.kind].spend += r.spend;
      r.review = ["zero", "high"].includes(r.kind);
      r.reference = ["high", "good"].includes(r.kind)
        ? (r.attributed * goals.target_bp) / 10000 / r.clicks
        : null;
      r.excess =
        r.kind === "high" ? Math.round(r.spend - (r.attributed * goals.target_bp) / 10000) : null;
    }
    items.sort(
      (a, b) =>
        order.indexOf(a.kind) - order.indexOf(b.kind) || b.spend - a.spend || b.clicks - a.clicks,
    );
    items.forEach((r, i) => (r.id = i));
    const review = {
      count: categories.zero.count + categories.high.count,
      spend: categories.zero.spend + categories.high.spend,
    };
    return { items, total, categories, review };
  }
  return { analyze, labels, dimensions, dims, detailKeys };
})();
