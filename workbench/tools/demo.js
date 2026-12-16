"use strict";

// Only bundled into demo.html. No real shop data is read in this mode.
window.SAMPLE.open = async function () {
  if (!this.history) {
    if (typeof DecompressionStream === "undefined")
      throw Error("离线演示需要近期版本的 Chrome、Edge、Safari 或 Firefox。");
    const bytes = Uint8Array.from(atob(this.archive), (c) => c.charCodeAt(0));
    const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
    this.history = await new Response(stream).json();
    delete this.archive;
  }
  return this.session;
};
window.SAMPLE.period = function (id) {
  return this.periods.find((m) => m.id === Number(id));
};
window.SAMPLE.report = function (days, end) {
  const { base, history } = this;
  const keys = Object.keys(history[0].total);
  const stop = history.findIndex((d) => d.day === end) + 1;
  if (stop < days || days < 1 || days > this.session.reportDays) throw Error("所选日期超出演示数据范围");
  const start = stop - days;
  const period = history.slice(start, stop);
  const prior = history.slice(Math.max(0, start - days), start);

  // Sum daily amounts in cents. Unknown profit/settlement stays unknown.
  function aggregate(rows, sku) {
    const result = {};
    for (const k of keys) {
      let value = 0;
      for (const row of rows) {
        const v = sku === undefined ? row.total[k] : row.skus[sku][k];
        if (v == null) {
          value = null;
          break;
        }
        value += v;
      }
      result[k] = value;
    }
    if (rows.length !== days) result.profit = result.settled = null;
    return result;
  }
  const products = base.products.map((p) => ({
    ...p,
    stats: aggregate(period, p.sku),
    before: aggregate(prior, p.sku),
  }));
  const terms = new Map();
  const orders = [],
    refunds = [];
  for (const row of [...period].reverse()) {
    for (const t of row.terms) {
      const key = JSON.stringify([t.sku, t.campaign, t.term]);
      const target = terms.get(key);
      if (!target) terms.set(key, { ...t });
      else for (const k of ["spend", "clicks", "attributed"]) target[k] += t[k];
    }
    orders.push(...row.orders.slice(0, 250 - orders.length));
    refunds.push(...row.refunds.slice(0, 250 - refunds.length));
  }
  return {
    ...base,
    start: period[0].day,
    end,
    days,
    covered: period.reduce((n, row) => n + row.covered, 0),
    priorCovered: prior.reduce((n, row) => n + row.covered, 0),
    total: aggregate(period),
    before: aggregate(prior),
    daily: period.map(({ day, total }) => ({ day, ...total })),
    products: products.sort((a, b) => b.stats.sales - a.stats.sales),
    terms: [...terms.values()].sort((a, b) => b.spend - a.spend),
    orders,
    refunds,
  };
};
