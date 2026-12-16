"use strict";

// The computer is the only place where a device can be approved or a new code issued.
const phoneSetup = (() => {
  let status = null,
    pairing = null,
    timer,
    busy = false,
    revision = 0;
  const names = {
    codex: "ChatGPT · Codex",
    ollama: "本机 Ollama",
    openai: "OpenAI",
    deepseek: "DeepSeek",
  };
  const displayTime = (seconds) =>
    new Date(seconds * 1000).toLocaleString("zh-CN", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
  function reset() {
    ++revision;
    clearInterval(timer);
    pairing = status = null;
    busy = false;
  }
  const guide = () => `<section class="panel box stack phone-guide">
    <div class="row"><h2>首次连接</h2>${pill("外出可用", "blue")}</div>
    <ol>
      <li><b>电脑和手机安装 Tailscale</b><p>两台设备登录同一个个人账号，打开连接。手机使用移动数据也可以。</p><a href="https://tailscale.com/download" target="_blank" rel="noopener noreferrer">下载 Tailscale ${icon("up", 14)}</a></li>
      <li><b>开启私有 HTTPS</b><p>在 Tailscale 的 DNS 设置中启用 MagicDNS 和 HTTPS Certificates。证书公开记录会包含设备域名，请避免使用敏感名称。</p><a href="https://login.tailscale.com/admin/dns" target="_blank" rel="noopener noreferrer">打开 DNS 设置 ${icon("up", 14)}</a></li>
      <li><b>在这里绑定手机</b><p>开启手机访问，选择可见店铺。用手机相机扫描二维码，或在手机浏览器输入配对码。</p><small>电脑需保持开机、联网，Harbor 可在后台运行。</small></li>
    </ol>
  </section>`;
  const homeTips = () => `<details class="panel box phone-tips"><summary>添加到手机主屏幕</summary>
    <p>iPhone 用 Safari 打开手机地址，点「分享 → 添加到主屏幕」。安卓用 Chrome 打开地址，点菜单里的「添加到主屏幕」或「安装应用」。</p>
    <p>建议先添加图标，再从图标打开，用电脑显示的 8 位配对码绑定。若系统将主屏幕和浏览器分开保存，请为主屏幕图标另生成一次配对码。</p>
    <p>连接失败时，请检查两台设备的 Tailscale 状态、网络访问规则及电脑是否休眠。新证书生效可能需要一点时间。切勿转发工作台端口或开启 Funnel。</p>
  </details>`;

  function deviceCard(d) {
    const included = d.stores.includes(store.id),
      approved = d.ai.includes(store.id);
    const shops = session.stores
      .filter((s) => d.stores.includes(s.id))
      .map((s) => esc(s.name))
      .join("、");
    return `<article class="phone-device">
      <span class="phone-device-icon">${icon("phone", 24)}</span>
      <div class="fill"><h2>${esc(d.label)} ${pill(!d.matches ? "网络已变更" : approved ? "本店 AI 已授权" : "只读", approved ? "green" : "grey")}</h2>
      <p>${shops}</p><small>${d.seen ? "最近访问 " + displayTime(d.seen) : "绑定于 " + displayTime(d.paired)} · 到期 ${displayTime(d.expires)}</small></div>
      <div class="actions">${status.enabled && d.matches && included ? btn("phone-ai", approved ? "停用本店 AI" : "授权本店 AI", "ai", "", d.id) : ""}
        ${btn("phone-revoke", "解除绑定", "", "danger-link", d.id)}</div>
    </article>`;
  }

  function body(message = "", bad = false) {
    const on = status?.enabled;
    const warning = message || status?.warning;
    const address = on
      ? `<div class="phone-link"><span>${esc(status.url)}</span>${btn("phone-copy", "复制地址", "copy")}</div>`
      : "";
    return `<section class="panel phone-hero">
      <div class="phone-signal">${icon("phone", 30)}<i></i></div>
      <div class="fill stack">
        <h2>用手机看店 ${pill(offline ? "离线演示" : on ? "已开启" : "未开启", on ? "green" : "grey")}</h2>
        <p>${offline ? "启动电脑本地版后，在这里为手机授权。演示文件没有真实连接。" : on ? "在已连接 Tailscale 的手机上打开下方地址。新设备需先绑定。" : "通过 Tailscale 加密访问，电脑端和手机端共用一份店铺数据。手机只读，AI 问答需单独授权。"}</p>
        ${address}
        ${
          offline
            ? ""
            : on
              ? `<small>${status.remember ? "下次启动工作台时将尝试恢复只读访问" : "仅本次运行开启"} · 只允许同一 Tailscale 账号访问</small>`
              : `<label class="check"><input id="phone-remember" type="checkbox" ${status?.remember ? "checked" : ""}>下次启动工作台时自动恢复只读访问</label>`
        }
        ${warning ? hint(esc(warning), bad || !message ? "amber" : "") : ""}
        ${offline ? "" : `<div class="actions">${on ? btn("phone-issue", "绑定手机", "plus", "primary") + btn("phone-stop", "关闭手机访问", "power") : btn("phone-enable", "开启手机访问", "shield", "primary") + btn("phone-check", "检测连接", "sync") + (status?.remember ? btn("phone-stop", "取消自动开启") : "")}</div>`}
      </div>
    </section>
    ${!on ? guide() : ""}
    ${
      offline
        ? ""
        : `<section class="panel box stack">
      <div class="row"><h2>已绑定设备 · ${status.devices.length}</h2>${btn("phone-refresh", "刷新", "sync")}</div>
      ${
        status.devices.length
          ? `<div>${status.devices.map(deviceCard).join("")}</div>
      <small>当前店铺为「${esc(store.name)}」。切换顶部店铺可分别管理 AI 权限。设备绑定有效期为 30 天。</small>`
          : `<p>还没有绑定设备。每台手机需要单独配对，可随时在这里解除绑定。</p>`
      }
    </section>`
    }
    ${on ? guide() : ""}
    ${homeTips()}`;
  }

  function render(message = "", bad = false) {
    const target = $("#phone-setup");
    if (target && status) target.innerHTML = body(message, bad);
  }
  async function refresh(message = "") {
    const my = ++revision;
    try {
      const result = await api("phone/status");
      if (my !== revision || !$("#phone-setup")) return;
      status = result;
      render(message);
    } catch (e) {
      if ($("#phone-setup") && my === revision)
        $("#phone-setup").innerHTML =
          hint(esc(e.message), "amber") + btn("phone-refresh", "重试", "sync");
    }
  }
  function view() {
    if (offline) return `<div id="phone-setup" class="stack">${body()}</div>`;
    queueMicrotask(() => refresh());
    return '<div id="phone-setup" class="stack"><section class="panel boot">正在读取手机访问状态…</section></div>';
  }
  function ticketDone(cancel = false) {
    const old = pairing;
    pairing = null;
    clearInterval(timer);
    const box = $("#phone-ticket");
    if (box) box.remove();
    if (cancel && old && session?.user) api("phone/cancel", { ticket: old.id }).catch(() => {});
  }
  document.querySelector("#modal").addEventListener("close", () => {
    if (pairing && !modal.open) ticketDone(true);
  });

  function displayTicket(result) {
    pairing = { id: result.id, expires: Date.now() + (result.expires - result.now) * 1000 };
    const id = result.id;
    const rendered = new Set(status.devices.map((d) => d.id));
    dialog(
      "绑定手机",
      `<div id="phone-ticket" class="stack">
      <p>手机开启 Tailscale 后，用系统相机扫码，在手机页面确认绑定。</p>
      <img class="phone-qr" alt="一次性手机配对二维码" src="${esc(result.image)}">
      <div class="phone-code"><small>也可在手机页面输入 8 位配对码</small>
        <b>${esc(result.code.slice(0, 4))} ${esc(result.code.slice(4))}</b>
        <span class="dim" id="phone-countdown"></span></div>
      <div class="phone-link"><span>${esc(result.url)}</span>${btn("phone-copy", "复制地址", "copy")}</div>
      <small>仅限本人使用。配对成功、关闭弹窗或生成新码后失效。请勿截图转发。</small>
      ${btn("close", "取消配对")}</div>`,
    );
    let polling = false,
      ticks = 0;
    const tick = async () => {
      if (pairing?.id !== id) return;
      if (!$("#phone-countdown") || !modal.open) return ticketDone(true);
      const seconds = Math.max(0, Math.ceil((pairing.expires - Date.now()) / 1000));
      $("#phone-countdown").textContent =
        `剩余 ${Math.floor(seconds / 60)} 分 ${String(seconds % 60).padStart(2, "0")} 秒`;
      if (seconds && (++ticks % 2 || polling)) return;
      polling = true;
      try {
        const data = await api("phone/status");
        if (pairing?.id !== id || !modal.open) return;
        if (!seconds || data.ticket !== id) {
          const device = data.devices.find((d) => !rendered.has(d.id));
          ticketDone(!seconds);
          modal.close();
          status = data;
          render(
            device
              ? `「${device.label}」已绑定，可以在手机上查看店铺。`
              : "配对码已失效，请重新生成。",
            !device,
          );
        }
      } catch {
        if (!seconds && pairing?.id === id) {
          ticketDone(true);
          modal.close();
          refresh();
        }
      } finally {
        polling = false;
      }
    };
    clearInterval(timer);
    timer = setInterval(tick, 1000);
    tick();
  }
  function showIssue() {
    dialog(
      "选择可见店铺",
      `<form id="phone-issue" class="stack">
      ${field("设备备注", "label", "我的手机", "text", 'required maxlength="32" autocomplete="off"')}
      <div class="phone-shops">${session.stores.map((s) => `<label class="check"><input type="checkbox" name="shop" value="${s.id}" ${s.id === store.id ? "checked" : ""}>${esc(s.name)} ${s.demo ? pill("模拟数据", "orange") : ""}</label>`).join("")}</div>
      ${hint("手机可查看所选店铺的销量、利润、库存和广告数据。已连接 Marketplace 的店铺在手机看销量时会自动查询订单件数。新增店铺不会自动授权，AI 问答默认关闭。")}
      ${submit("生成一次性配对码")}</form>`,
    );
  }
  function confirmAction(id, title, text, submitLabel) {
    dialog(
      title,
      `<form id="${id}" class="stack"><p>${text}</p><div class="formgrid">${btn("close", "取消")}${submit(submitLabel)}</div></form>`,
    );
  }
  let selected;
  async function act(k, v) {
    if (k === "phone-menu") return go("phone");
    if (offline || busy) return;
    if (k === "phone-refresh") return refresh();
    if (k === "phone-copy") {
      try {
        await navigator.clipboard.writeText(status.url);
        toast("已复制手机地址");
      } catch {
        window.prompt("复制手机地址", status.url);
      }
      return;
    }
    if (k === "phone-issue") return showIssue();
    if (k === "phone-stop")
      return confirmAction(
        "phone-stop",
        "关闭手机访问？",
        "将立即停止手机连接，取消自动开启并清除临时 AI 授权。已绑定的设备在有效期内可于下次开启后继续查看。",
        "确认关闭",
      );
    if (k === "phone-revoke" || k === "phone-ai") {
      const d = status.devices.find((d) => d.id === v);
      if (!d) return refresh();
      selected = { device: d.id, store: store.id };
      if (k === "phone-revoke")
        return confirmAction(
          "phone-revoke",
          "解除绑定？",
          `「${esc(d.label)}」将失去所有店铺的访问权限，再次访问需重新配对。`,
          "解除绑定",
        );
      const approved = d.ai.includes(store.id);
      if (!approved && !store.model)
        return dialog(
          "请先连接 AI 模型",
          `<div class="stack"><p>当前店铺尚未连接可用模型。请在电脑完成连接，再回来给手机授权。</p>${btn("nav", "打开 API 与 AI 设置", "connections", "primary", "connections")}</div>`,
        );
      selected.allow = !approved;
      if (approved)
        return confirmAction(
          "phone-ai",
          "停用手机 AI？",
          `「${esc(d.label)}」将不能使用「${esc(store.name)}」的模型，仍可查看报表。`,
          "确认停用",
        );
      const m = store.model;
      Object.assign(selected, {
        provider: m.provider,
        name: m.name,
        binding: m.binding || "",
        confirm: true,
      });
      return confirmAction(
        "phone-ai",
        "授权本店 AI 问答？",
        `允许「${esc(d.label)}」使用「${esc(store.name)}」的 ${esc(names[m.provider])} · ${esc(m.name)}。${m.provider === "ollama" ? "仅使用本机模型。" : "每次云端提问会要求手机确认，可能消耗订阅用量或产生 API 费用。"}授权仅在本次电脑登录和当前模型连接有效期间生效。`,
        "确认授权",
      );
    }
    const target = document.querySelector(`#phone-setup [data-action="${k}"]`);
    if (!target) return;
    const remember = Boolean($("#phone-remember")?.checked);
    busy = true;
    target.disabled = true;
    target.textContent = "正在检测…";
    try {
      if (k === "phone-check") {
        await api("phone/check", {});
        render("Tailscale 已连接，HTTPS 证书功能可用。现在可以开启手机访问。");
      } else if (k === "phone-enable") {
        status = await api("phone/enable", { remember });
        render("手机访问已开启。请点「绑定手机」选择可见店铺。");
      }
    } catch (e) {
      render(e.message, true);
    } finally {
      busy = false;
      if ($("#phone-remember")) $("#phone-remember").checked = remember;
    }
  }
  async function submitForm(form) {
    const id = form.id;
    if (offline) return;
    if (id === "phone-issue") {
      const fd = new FormData(form),
        stores = fd.getAll("shop").map(Number);
      if (!stores.length) throw Error("请至少选择一家店铺。");
      const result = await api("phone/issue", { label: fd.get("label").trim(), stores });
      if (!modal.open || page !== "phone") return api("phone/cancel", { ticket: result.id });
      return displayTicket(result);
    }
    if (id === "phone-ai" && store.id !== selected.store) throw Error("已切换店铺，请重新确认。");
    const payload =
      id === "phone-ai" ? selected : id === "phone-revoke" ? { device: selected.device } : {};
    status = await api("phone/" + id.slice(6), payload);
    modal.close();
    render();
    toast(
      id === "phone-stop"
        ? "已关闭手机访问"
        : id === "phone-revoke"
          ? "已解除设备绑定"
          : "已更新本店 AI 权限",
    );
  }
  return { view, act, submitForm, reset };
})();
