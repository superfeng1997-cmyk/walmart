"use strict";

// Only a local File reference is kept while its column picker is open.
const reportFiles = (() => {
  const labels = {
    day: "日期 · Date",
    sku: "卖家 SKU",
    item: "推广商品 Item ID",
    campaign: "活动 ID / 名称",
    group: "广告组",
    term: "投放词 · Bidded Keyword",
    clicks: "点击量",
    spend: "广告花费 · USD",
    attributed: "总归因销售额 · USD",
    title: "商品名称",
    price: "标价 · USD",
    listing: "发布状态",
    parent: "变体组 ID",
  };
  const fields = {
    ads: ["day", "campaign", "sku", "item", "clicks", "spend", "attributed", "group", "term"],
    products: ["sku", "item", "title", "price", "listing", "parent"],
  };
  const native = (k) => k === "ads" || k === "products";
  const status = (s) => pill(s, s === "原表可导入" ? "green" : s === "需整理" ? "orange" : "grey");
  let current = null;
  function source(k) {
    const [site, name, code, type, note] = session.sources[k];
    return `<div class="report-source"><div class="row wrap"><strong>${esc(name)}</strong>${status(type)}</div>
  <small>${esc(site)}${code ? "　·　" + esc(code) : ""}</small>
  <p>${esc(note)}</p>${k === "ads" ? `<p>有 Date 列可按天统计。没有 Date 列时直接上传，在下一步选择下载时的时间范围。推荐先导入商品表，再上传关键词表。</p>${link("report-help", "查看下载与匹配说明")}` : ""}</div>`;
  }
  function picker(k, allowed) {
    if (!allowed)
      return hint(
        offline ? "离线演示仅展示导入流程。请启动本地版上传文件。" : "当前账号无此报表的导入权限。",
      );
    return `<form id="import" class="stack" data-kind="${k}"><label>${native(k) ? "选择原始报表或模板" : "选择模板 CSV"}<input required type="file" accept="${native(k) ? ".csv,.tsv,.txt,.xlsx,.zip" : ".csv,text/csv"}" name="csv"></label>
   <small>${native(k) ? "CSV、TSV、XLSX 或单报表 ZIP · 系统按表头识别" : "UTF-8 编码，保留模板表头"} · 最多 10 MB</small>
   ${submit("预览导入")}</form>`;
  }
  function guide() {
    dialog(
      "Walmart Connect · 下载广告原表",
      `<div class="stack guide-text">
  <div><h2>1　选择广告报表</h2><p>到 Walmart Connect Ad Center 的 Reports 中查找 On-demand Reports。先导入 <b>Item Performance</b>（ItemPerformance_ 开头），再导入 <b>Item Keyword Performance</b>（ItemKeywordPerformance_ 开头）。工作台按 Item Id 对应 SKU Id。</p></div>
  <div><h2>2　确认下载时选的时间范围</h2><p>没有 Date 列时选「全部时间」「自定义起止日期」或「日期待核实」，可直接保留整段汇总。文件名里的时间是生成时间。需要按天核算利润时，下载带 Date 的 Daily 明细，保留推广商品标识、Campaign、Clicks、Ad Spend 和 Total Attributed Sales。</p></div>
  <div><h2>3　核对广告指标</h2><p>核对店铺、日期、时区、总花费和归因窗口。不同报表不要相加。日报仅有 Item Id 时，可用 Seller Center 的 Item Report 建立本店商品对应关系，或在预览时逐个选择。确认所有商品日报已录入后，再核对广告覆盖日期。</p></div>
  ${hint("Campaign Performance、Ad Group Performance、Keyword Performance 等无商品字段的日报可选「独立分析」，不分摊到商品利润。Seller Center 的 Item Performance Report 是经营报表，请勿当作广告报表使用。", "amber")}
  <div class="actions">${btn("report-sample", "下载模拟广告示例", "download")}${btn("report-catalog", "全部报表清单", "data")}</div>
  </div>`,
      true,
    );
  }
  function sources() {
    const list = [];
    for (const [id, entry] of Object.entries(session.sources)) {
      if (id !== "ads") {
        list.push([id, session.specs[id].label, entry]);
        continue;
      }
      for (const [key, [name, label, notes]] of Object.entries(session.adReports))
        list.push([
          id,
          key === "campaign" || key === "adGroup" ? label : label + "广告",
          [
            "Walmart Connect · Ad Center",
            name,
            ["adItem", "itemKeyword", "keyword", "adGroup"].includes(key) ? key : "",
            "原表可导入",
            notes +
              " 无 Date 时选择原统计范围。有 Date 时按天导入。保留活动、点击、花费与总归因销售额。",
          ],
        ]);
    }
    list.push(
      [
        "payouts",
        "核对履约费",
        [
          "Seller Center · WFS",
          "WFS Settlement Report",
          "SETTLEMENT",
          "仅供核对",
          "核对 WFS 结算明细，避免与 Recon Report 重复扣费。",
        ],
      ],
      [
        "payouts",
        "核对打款",
        [
          "Seller Center · Payments",
          "Payment Statement Report",
          "",
          "仅供核对",
          "付款周期汇总无法直接对应销售日及 SKU。",
        ],
      ],
      [
        "rivals",
        "核对购物车",
        [
          "Seller Center",
          "Buy Box Report",
          "BUYBOX",
          "仅供核对",
          "可辅助核对购物车表现。对标商品的到手价另行记录。",
        ],
      ],
    );
    return list;
  }
  function catalog() {
    const rows = sources()
      .map(
        ([k, label, [site, name, code, type, note]]) =>
          `<div class="report-guide-row"><div><small>${esc(site)}</small><strong>${esc(name)}</strong>${code ? `<small>${esc(code)}</small>` : ""}</div>
    <div><div class="row wrap"><b>${esc(label)}</b>${status(type)}</div><p>${esc(note)}</p></div>
    ${btn("report-choose", "查看", "right", "", k)}</div>`,
      )
      .join("");
    dialog(
      "报表下载清单",
      `<div class="stack">
   ${hint("按美国站常用英文名在对应后台查找，接口代码用于辅助识别。不同账号菜单可能不同，实际以后台和表头为准。已通过 API 获取的数据无需重复上传。")}
   <div class="actions">${btn("report-export", "下载清单 CSV", "download")}${link("report-help", "广告下载说明")}</div>
   <div class="report-index">${rows}</div></div>`,
      true,
    );
  }
  function options() {
    return Object.entries(session.specs).map(([k, s]) => [k, s.label + " · " + session.sources[k][1]]);
  }
  function intro() {
    return `<section class="panel ad-entry"><div class="tile orange">${icon("ads", 21)}</div>
    <div class="fill"><h2>Walmart Connect</h2><small>商品与关键词 · 全部时间、自定义日期或按天明细</small></div>
    <div class="actions">${link("report-help", "下载说明")}${isAdmin() ? btn("nav", "广告 API 设置", "connections", "", "connections") : ""}${canWrite() ? btn("report-ads", "导入广告报表", "upload", "primary") : ""}</div>
  </section>`;
  }
  function views() {
    const available = Object.entries(R.adViews || {});
    if (!available.length) return "";
    return `<div class="actions breakdown-tabs">${btn("tab", "商品广告 · 计入利润", "", "" + (!R.adViews[tab] ? "primary" : ""), "")}
      ${available.map(([key, v]) => btn("tab", session.adReports[v.level][1] + " · " + v.window, "", tab === key ? "primary" : "", key)).join("")}</div>`;
  }
  function act(k, v) {
    if (["report-copy-period", "report-archive", "report-close-archive"].includes(k))
      return adPeriods.act(k);
    if (k === "report-help") return guide();
    if (k === "report-catalog") return catalog();
    if (k === "report-choose") {
      kind = v;
      return go("data");
    }
    if (k === "report-sample")
      return download(
        "Harbor-Item-Performance-Sample",
        [
          [
            "Date",
            "Campaign ID",
            "Ad Group ID",
            "Item ID",
            "SKU",
            "Clicks",
            "Ad Spend",
            "Total Attributed Sales (14 Days)",
          ],
          [dateOff(session.today, -1), "10101", "5101", "900000001", "A-001", 22, "$6.48", "$49.95"],
        ]
          .map((r) => csvRow(r))
          .join("\r\n"),
      );
    if (k === "report-export") {
      const guideRows = sources().map(([, label, [site, name, code, type, note]]) => [
        label,
        site,
        name,
        code,
        type,
        note,
      ]);
      return download(
        "Harbor-Walmart-US-Reports",
        [["用途", "来源", "报表名称或资料", "报表代码或别名", "导入方式", "注意事项"], ...guideRows]
          .map((r) => csvRow(r, true))
          .join("\r\n"),
      );
    }
    if (k === "report-ads")
      return dialog(
        "导入广告报表",
        `<div class="stack">${source("ads")}${picker("ads", canWrite() && !offline)}<div class="actions">${btn("report-sample", "下载模拟广告示例", "download")}${link("adsimport", "去数据中心")}</div></div>`,
        true,
      );
  }
  function read(file) {
    const reader = new FileReader();
    return new Promise((resolve, reject) => {
      reader.onload = () => resolve(reader.result.split(",")[1] || "");
      reader.onerror = () => reject(Error("无法读取文件，请检查文件是否被占用。"));
      reader.readAsDataURL(file);
    });
  }
  async function upload(file, k, settings = {}) {
    if (file.size > 10485760) throw Error("报表过大，建议按日期拆分");
    if (!native(k)) {
      let content;
      try {
        content = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      } catch {
        throw Error("请使用 UTF-8 编码的标准 CSV 模板。");
      }
      return inspect({ kind: k, content });
    }
    const shop = store;
    const content = await read(file);
    if (store !== shop) return;
    const batch = { kind: k, source: "upload", content, ...settings };
    const result = await api(path("preview"), batch);
    if (store !== shop) return;
    if (!result.match) {
      current = null;
      return inspect(batch, result);
    }
    current = { file, k, shop, settings };
    match(result.match);
  }
  function match(result) {
    const { kind: k, fields: headers, mapping, sales, unmapped } = result;
    const ads = k === "ads";
    const columns = headers.flatMap((s, i) => (s ? [[i, `${i + 1} · ${s}`]] : []));
    const expected = new Set(ads ? ["day", "campaign", "clicks", "spend", "attributed"] : ["sku"]);
    if (result.period) expected.delete("day");
    const choices = fields[k]
      .map((f) => {
        const options =
          f === "attributed" && sales.length ? columns.filter(([i]) => sales.includes(i)) : columns;
        const required = expected.has(f);
        return select(
          (required ? "* " : "") + (f === "item" && !ads ? "Item ID" : labels[f]),
          "map_" + f,
          [["", required ? "请选择对应列" : "不使用"], ...options],
          mapping[f] ?? "",
        );
      })
      .join("");
    const many = result.unmapped_count > 30;
    const items = unmapped.length
      ? `${hint(`有 ${result.unmapped_count} 个 Item ID 未匹配。${many ? "请先导入 Item Report 批量建立对应关系。" : "请选择正确的推广 SKU。确认导入后，本店会记住这些对应关系。"}`, "amber")}
     ${many ? "" : `<div class="formgrid">${unmapped.map((item) => select("Item ID " + item, "bind_" + item, [["", "请选择店内 SKU"], ...R.products.map((p) => [p.sku, p.sku + " · " + p.title])], "")).join("")}</div>`}`
      : "";
    dialog(
      result.period ? "核对广告报表范围" : ads ? "匹配广告报表列" : "匹配商品报表列",
      `<form id="report-match" class="stack">
    <div><h2>${esc(store.name)} · ${num(result.count)} 行</h2><small>${ads ? "逐列核对，尤其是推广 SKU 或 Item ID、日期和 USD 总归因销售额。" : "首次导入商品需选择 SKU、商品名、标价及发布状态。"}仅在确认导入后写入本机。</small></div>
    ${ads && sales.length > 1 ? hint("识别到多个归因销售额列，请明确选择一个归因窗口。", "amber") : ""}
    ${
      result.period
        ? adPeriods.form(result)
        : ads
          ? select(
              "数据用途",
              "purpose",
              [
                ["ledger", "商品广告 · 按 SKU 计入利润"],
                ["analysis", "独立分析 · 活动、广告组或关键词，不计入利润"],
              ],
              result.analysis ? "analysis" : "ledger",
            )
          : ""
    }
    ${ads && result.analysis && !result.period ? hint("未识别到推广商品列，已选独立分析。若实际有 SKU 或 Item ID，请选择正确列并切换为商品广告。") : ""}
    ${ads ? "" : `<label class="check"><input type="checkbox" name="links_only" ${result.links_only ? "checked" : ""}>只建立 Item ID 与已有 SKU 的对应关系，保留标题、标价和状态</label>`}
    ${result.period ? `<details class="mapped-cols" ${[...expected].some((k) => mapping[k] == null) ? "open" : ""}><summary>核对列匹配 · 已识别 ${Object.keys(mapping).length} 项</summary><div class="formgrid">${choices}</div></details>` : `<div class="formgrid">${choices}</div>`}
    ${items}
    ${ads && !result.period ? `<small>同一天计入利润的广告只选一种报表和归因窗口。建议优先选活动 ID，后续沿用相同分组列。请核对报表日期、时区和美元币种。</small>` : ""}
    ${many ? btn("report-choose", "去导入 Item Report", "data", "primary", "products") : submit("检查并预览")}
  </form>`,
      true,
    );
    for (const key of expected) $("#report-match [name=map_" + key + "]").required = true;
    for (const e of $$('#report-match [name^="bind_"]')) e.required = true;
  }
  function submitMatch(data) {
    if (!current || current.shop !== store) throw Error("店铺已切换，请重新选择文件。");
    const mapping = {},
      items = {};
    for (const [key, val] of data) {
      if (key.startsWith("map_") && val !== "") mapping[key.slice(4)] = Number(val);
      if (key.startsWith("bind_") && val) items[key.slice(5)] = val;
    }
    return upload(current.file, current.k, {
      mapping,
      items,
      links_only: data.has("links_only"),
      analysis: data.get("purpose") === "analysis",
      ...adPeriods.values(data),
    });
  }
  function summary(data) {
    const m = data.report;
    if (!m) return "";
    const ad = data.kind === "ads";
    const amounts = ad
      ? `<div class="facts"><div><small>花费</small><b>${usd(m.spend)}</b></div><div><small>点击</small><b>${num(m.clicks)}</b></div><div><small>归因销售</small><b>${usd(m.attributed)}</b></div></div>`
      : "";
    if (m.period) return adPeriods.summary(m, amounts);
    return `<div class="report-summary stack"><div class="row wrap"><h2>${esc(m.title)}</h2>${pill(m.raw + " 行原表", "blue")}${ad ? pill("归因 · " + m.window, "purple") : ""}</div>
  ${ad ? `<p>${m.start} 至 ${m.end} · ${m.days} 个有记录日 · ${m.analysis ? "独立分析" : num(m.sku_count) + " 个 SKU"}<br>归因列　${esc(m.sales_column)}</p>` : ""}
  ${amounts}
  ${ad && (m.start < R.start || m.end > R.end) ? hint("部分日期在当前查看范围外，导入后请调整报表日期查看。", "amber") : ""}
  ${m.reset_coverage ? hint(`涉及 ${m.reset_coverage} 个已确认日期的广告明细变动，提交后需重新核对这些日期。`, "amber") : ""}
  <small>${m.new_items ? "本次新增 " + m.new_items + " 个 Item ID 对应关系。" : ""}${m.analysis ? "仅在广告表现中独立查看，不影响商品成本、利润和广告覆盖。" : m.report === "links" ? "只更新对照，不改变商品资料。" : ad ? "按报表日期、推广 SKU、活动与分组汇总。导入后请单独核对广告覆盖日期。" : ""}</small></div>`;
  }
  document.addEventListener(
    "close",
    (e) => {
      if (e.target.id === "modal" && !e.target.open) current = null;
    },
    true,
  );
  return {
    picker,
    source,
    options,
    intro,
    views,
    act,
    upload,
    submitMatch,
    summary,
    reset: () => {
      current = null;
      adPeriods.clear();
    },
  };
})();
