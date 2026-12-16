"use strict";

// The browser only sees a per-login revision. OAuth and model calls belong to Codex.
const chatgptAccess = (() => {
  const area = () => $("#codex-access");
  const mb = (bytes) => Math.ceil(bytes / 1000000);
  const guide = `<div><h2>ChatGPT 订阅 · Codex</h2>
    <p>选择「ChatGPT 订阅」，确认安装官方 Codex 组件，再点「使用 ChatGPT 登录」。在 OpenAI 页面完成授权，回到当前店铺选择模型，确认测试并启用。无需 API Key。</p>
    <p>可用模型和用量由账号的 Codex 权限决定。这里不会读取你的 ChatGPT 历史对话或自动切换到付费 API。广告分析沿用本店勾选的记忆。</p>
    <p>凭据仅在本次 Codex 进程中使用。停用、退出工作台或结束程序后要重新授权。若页面没有打开，请点「重新打开登录页」。同一时间只能有一家店铺等待浏览器授权。</p></div>`;
  const steps = (at) =>
    `<ol class="cdx-steps">${["安装组件", "官方登录", "启用模型"]
      .map(
        (t, i) =>
          `<li class="${i < at ? "done" : i === at ? "current" : ""}" ${i === at ? 'aria-current="step"' : ""}><b>${i < at ? "✓" : i + 1}</b>${t}</li>`,
      )
      .join("")}</ol>`;
  const banner = () =>
    `<div class="cdx-title">${icon("shield", 17)}<b>ChatGPT 订阅</b><span>通过 Codex</span>${link("connect-guide", "接入说明", "codex")}</div>`;
  const terms = `<small>使用账号的 Codex 用量，无需 API Key。套餐权限和可用额度以 OpenAI 显示为准。</small>`;
  const access = "connections/codex";

  function fields() {
    if (offline)
      return `${banner()}${steps(0)}<p>在本地版完成官方登录，就可以用本店数据生成解读、继续追问。</p>${terms}${btn("connect-guide", "查看登录步骤", "arrow", "connect-preview", "codex")}`;
    const current = store;
    queueMicrotask(() => {
      if (store === current && area()) update("status");
    });
    return `${banner()}<div id="codex-access" aria-live="polite">正在检查本机组件…</div>`;
  }

  function installDialog(data) {
    dialog(
      "安装官方 Codex 组件",
      `<form class="stack" id="connect-download" data-codex="true">
      <p>从 npm 官方仓库下载 <strong>@openai/codex ${esc(data.version)}</strong>，约 ${mb(data.size)} MB。安装过程会核对下载包与程序文件，建议预留 ${Math.ceil((data.size + data.binary_size) / 1e8) * 100 + 100} MB 空间。</p>
      <p>仅安装到本机工作台数据目录，可供各店共用。各店独立授权，不读取电脑上已有的 Codex 登录信息。</p>
      <label class="check"><input type="checkbox" name="confirm_download" required>同意从 registry.npmjs.org 下载并安装组件。本次不发送店铺数据。</label>
      <div id="pull-status" aria-live="polite"></div>${submit("下载并安装")}<button type="button" id="pull-cancel" hidden>停止下载</button>
    </form>`,
    );
  }

  function content(data, route) {
    const { state, plan, models } = data;
    if (state === "elsewhere")
      return (
        hint("本店正在其他工作台会话中使用 Codex。请先在原会话中停用，或重启工作台。", "amber") +
        link("connect-codex-status", "重新检查")
      );
    if (state === "missing") {
      if (!data.size) return hint("这台电脑暂不支持 Codex 组件。可以使用其他模型服务。", "amber");
      return `${steps(0)}<div class="cdx-box"><b>首次使用，安装一次即可</b>
        <small>官方 Codex ${esc(data.version)} · 约 ${mb(data.size)} MB。安装完成后会引导你登录，无需配置开发环境。</small></div>
        ${terms}${btn("connect-codex-install", "安装 Codex 组件", "download", "primary")}`;
    }
    if (state === "ready")
      return `${steps(1)}<div class="cdx-box"><b>组件已就绪</b>
        <small>在 OpenAI 官方页面完成授权后，回到这里选择模型。停用或退出工作台后，登录随即结束。</small></div>
        ${terms}${btn("connect-codex-login", "使用 ChatGPT 登录", "arrow", "primary")}`;
    if (state === "waiting")
      return `${steps(1)}<div class="cdx-box"><b>等待 OpenAI 授权</b>
        <small>请在新标签页完成登录，成功后此处会自动更新。登录链接 5 分钟内有效。</small></div>
        <div class="cdx-links"><a href="${esc(route)}" target="_blank" rel="noopener noreferrer">重新打开登录页 ↗</a>
        ${link("connect-codex-cancel", "取消登录")}</div>`;
    const enabled = store.model?.binding === data.binding;
    const selected = enabled && models.includes(store.model.name) ? store.model.name : models[0];
    return `${steps(2)}<div class="cdx-links"><strong>已登录 ChatGPT${plan ? " · " + esc(plan) : ""}</strong>
        ${link("connect-codex-refresh", "刷新列表")}${enabled ? "" : link("connect-codex-cancel", "退出授权")}</div>
      ${select(
        "可用模型",
        "name",
        models.map((n) => [n, n]),
        selected,
      )}
      <label class="check"><input type="checkbox" name="confirm_cost" required>同意发送「请只回复 OK。」测试连接并使用 Codex 用量。测试不含店铺数据。</label>
      ${submit("测试并启用")}`;
  }

  // Keep state local to the visible form. Never redirect a new store's authorization tab.
  let revision = 0;
  const states = new WeakMap();
  const binding = () => states.get(area())?.binding;
  async function update(action) {
    const node = area();
    if (!node || offline || !store) return;
    const current = store,
      token = ++revision,
      old = states.get(node);
    const valid = () => current === store && node.isConnected && token === revision;
    const popup = action === "login" ? window.open("about:blank", "_blank") : null;
    if (popup) {
      popup.opener = null;
      popup.document.title = "正在打开 OpenAI 登录页";
      popup.document.body.textContent = "正在连接本机 Codex，请稍候…";
    }
    if (action !== "status" || !old)
      node.innerHTML = `<small>${popup ? "正在启动本机 Codex…" : "正在检查连接…"}</small>`;
    $("#model-feedback").textContent = "";
    try {
      const data = await api(path(access), { action, binding: old?.binding });
      if (!valid()) {
        popup?.close();
        return;
      }
      states.set(node, data);
      const route =
        "/api/" +
        path(access + "/authorize") +
        "?binding=" +
        encodeURIComponent(data.binding || "");
      node.innerHTML = content(data, route);
      if (data.state === "waiting") {
        // A detached about:blank window may have no base URL (Safari/Chromium).
        if (popup && !popup.closed) popup.location.replace(new URL(route, location.origin).href);
        window.setTimeout(() => {
          if (valid()) update("status");
        }, 1800);
      } else {
        popup?.close();
        if (old?.state === "waiting" && data.state === "ready" && action === "status")
          toast("本次登录已结束，请重新登录。", true);
      }
    } catch (error) {
      popup?.close();
      if (!valid()) return;
      node.innerHTML =
        hint(esc(error.message), "amber") +
        `<div class="cdx-links">${link("connect-codex-status", "重新检查")}${old?.binding && old.binding !== store.model?.binding ? link("connect-codex-cancel", "取消登录") : ""}${old?.size && action === "login" ? link("connect-codex-install", "重新安装") : ""}</div>`;
    }
  }
  function act(action) {
    if (offline || !area()) return;
    if (action === "install") return installDialog(states.get(area()));
    return update(action);
  }
  return { guide, fields, act, binding };
})();
