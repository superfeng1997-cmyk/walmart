"use strict";

// All values are CT calendar dates, represented as ISO date strings. UTC arithmetic
// on these dates keeps days integral across both daylight-saving transitions.
const reportPeriod = (() => {
  const month = (day) => day.slice(0, 7) + "-01";
  const shiftMonth = (day, n) => {
    const d = new Date(month(day));
    d.setUTCMonth(d.getUTCMonth() + n);
    return d.toISOString().slice(0, 10);
  };
  const length = (a, b) => (Date.parse(b) - Date.parse(a)) / 86400000 + 1;
  const earliest = () => (offline ? offline.base.earliest : "2000-01-01");
  const comparable = (start, count) =>
    R.earliest && R.earliest <= dateOff(start, -count) && R.latest >= dateOff(start, -1);
  function presets() {
    const today = session.today,
      yesterday = dateOff(today, -1);
    return [
      ["today", "今天", today, today],
      ["yesterday", "昨天", yesterday, yesterday],
      ["month", "本月", month(today), today],
      ["last-month", "上月", shiftMonth(today, -1), dateOff(month(today), -1)],
      ...[7, 14, 30, 90].map((n) => [String(n), "近 " + n + " 天", dateOff(today, -n), yesterday]),
    ];
  }
  function issue(a, b) {
    if (!a || !b) return "请填写开始日期和结束日期";
    if (a > b) return "开始日期不能晚于结束日期";
    if (b > session.today || b.length !== 10 || a.length !== 10)
      return "结束日期不能晚于 " + session.today;
    if (a < earliest()) return "开始日期不能早于 " + earliest();
    if (!(length(a, b) <= session.reportDays)) return "单次最多可查 " + session.reportDays + " 天";
    return "";
  }
  function apply(a, b) {
    const error = issue(a, b);
    if (error) throw Error(error);
    return load({ days: length(a, b), end: b });
  }
  function preset(key) {
    const [, , a, b] = presets().find(([k]) => k === key);
    return apply(a, b);
  }
  function button() {
    const compact = R.start.startsWith(session.today.slice(0, 4));
    const label = (day) => (compact ? dateText(day) : day.replaceAll("-", "/"));
    const range = R.start === R.end ? label(R.start) : label(R.start) + " – " + label(R.end);
    return `<button data-action="calendar" aria-haspopup="dialog" title="报表日期 · 可自定义起止日期" aria-label="报表日期，${R.start} 至 ${R.end}，共 ${R.days} 天">${icon("calendar", 16)}${range} <span class="dim">${R.days} 天</span>${icon("down", 14)}</button>`;
  }
  function monthGrid(first) {
    const last = dateOff(shiftMonth(first, 1), -1);
    const offset = (new Date(first).getUTCDay() + 6) % 7;
    const cells = Array.from({ length: Number(last.slice(8)) }, (_, i) => {
      const day = dateOff(first, i);
      const isToday = day === session.today;
      return `<button type="button" data-day="${day}" aria-label="${day}" ${isToday ? 'aria-current="date"' : ""} ${day < earliest() || day > session.today ? "disabled" : ""} ${i === 0 ? 'style="grid-column:' + (offset + 1) + '"' : ""}>${i + 1}</button>`;
    }).join("");
    return `<div class="month-grid"><b>${first.slice(0, 4)} 年 ${Number(first.slice(5, 7))} 月</b>${[..."一二三四五六日"].map((d) => "<small>" + d + "</small>").join("")}${cells}</div>`;
  }
  function open() {
    // A local tab may have remained open on a product report past CT midnight.
    if (!offline)
      session.today = new Date().toLocaleDateString("sv-SE", { timeZone: "America/Chicago" });
    const choices = presets();
    const attrs = `required min="${earliest()}" max="${session.today}"`;
    dialog(
      "报表日期 · 美国中部时间",
      `<form id="period" novalidate>
        <div class="period-choices">${choices.map(([k, title]) => btn("period", title, "", "", k)).join("")}</div>
        <div class="period-label"><b>自定义日期</b><small>含首尾两天，最多 ${session.reportDays} 天</small></div>
        <div class="period-fields">
          ${field("开始日期", "start", R.start, "date", attrs)}
          ${icon("arrow", 16)}
          ${field("结束日期", "end", R.end, "date", attrs)}
        </div>
        <div class="month-picker">
          <button type="button" data-shift="-1" aria-label="上一个月">${icon("left", 17)}</button>
          <div class="months"></div>
          <button type="button" data-shift="1" aria-label="下一个月">${icon("right", 17)}</button>
        </div>
        <div class="period-notes">
          <span id="period-instruction"></span>
          <span>近 7、14、30、90 天均截至昨天，本月含今天。销量日报、库存和竞品不随此日期变化。</span>
          ${offline ? `<span>模拟数据可选范围为 ${earliest()} 至 ${session.today}。</span>` : "<span>本期销量按已导入的订单统计，不含单独读取的 API 快照。</span>"}
        </div>
        <div class="period-footer">
          <div id="period-info" aria-live="polite"></div>
          ${btn("close", "取消")}${submit("应用日期")}
        </div>
      </form>`,
    );
    modal.className = "period-dialog";
    const form = $("#period"),
      start = form.elements.start,
      end = form.elements.end;
    let anchor = month(R.end),
      pickingEnd = false;

    function months() {
      $(".months").innerHTML = monthGrid(shiftMonth(anchor, -1)) + monthGrid(anchor);
      $('[data-shift="-1"]').disabled = anchor <= month(earliest());
      $('[data-shift="1"]').disabled = anchor >= month(session.today);
    }
    function update() {
      const a = start.value,
        b = end.value,
        invalid = issue(a, b);
      const info = $("#period-info");
      info.classList.toggle("invalid", !!invalid);
      form.querySelector('[type="submit"]').disabled = !!invalid;
      $("#period-instruction").textContent = pickingEnd
        ? "再点一天选择结束日期，查单日可直接应用。"
        : "在日历上点选起止日期。只查一天时，点一次即可应用。";
      for (const cell of form.querySelectorAll("[data-day]")) {
        const d = cell.dataset.day;
        cell.classList.toggle("between", a < d && d < b);
        cell.setAttribute("aria-pressed", String(d === a || d === b));
      }
      // One tab stop per month. Arrow keys move within and across months.
      for (const grid of form.querySelectorAll(".month-grid")) {
        const initial =
          grid.querySelector('[aria-pressed="true"]:enabled') ||
          grid.querySelector('[aria-current="date"]:enabled') ||
          grid.querySelector("button:enabled");
        for (const cell of grid.querySelectorAll("button"))
          cell.tabIndex = cell === initial ? 0 : -1;
      }
      const shortcuts = form.querySelectorAll("[data-action=period]");
      choices.forEach(([, , first, last], i) =>
        shortcuts[i].setAttribute("aria-pressed", String(a === first && b === last)),
      );
      if (invalid) {
        info.textContent = invalid;
        return;
      }
      const count = length(a, b);
      const prior = comparable(a, count)
        ? `上期 ${dateOff(a, -count)} 至 ${dateOff(a, -1)}`
        : "上期订单记录不足，暂不显示环比";
      info.innerHTML = `<strong>共 ${count} 天</strong><small>${prior}</small>`;
    }
    form.addEventListener("input", () => {
      $("#modal .errorbox").textContent = "";
      pickingEnd = false;
      update();
    });
    form.addEventListener("change", (e) => {
      if (e.target.validity.valid) {
        anchor = month(e.target.value);
        months();
        update();
      }
    });
    form.addEventListener("keydown", (e) => {
      const day = e.target.dataset.day;
      const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[e.key];
      if (!day || !step || waiting) return;
      e.preventDefault();
      const target = dateOff(day, step);
      if (target < earliest() || target > session.today) return;
      const selector = `[data-day="${target}"]`;
      if (!form.querySelector(selector)?.offsetWidth) {
        anchor = month(target);
        months();
        update();
      }
      const cell = form.querySelector(selector);
      for (const c of cell.parentElement.querySelectorAll("button"))
        c.tabIndex = c === cell ? 0 : -1;
      cell.focus();
    });
    form.addEventListener("click", (e) => {
      if (waiting) return;
      const day = e.target.closest("[data-day]")?.dataset.day;
      const shift = e.target.closest("[data-shift]")?.dataset.shift;
      if (shift) {
        anchor = shiftMonth(anchor, Number(shift));
        months();
      } else if (day) {
        $("#modal .errorbox").textContent = "";
        if (!pickingEnd) start.value = end.value = day;
        else [start.value, end.value] = [start.value, day].sort();
        pickingEnd = !pickingEnd;
      } else return;
      update();
    });
    months();
    update();
  }
  return { button, open, apply, preset, comparable };
})();
