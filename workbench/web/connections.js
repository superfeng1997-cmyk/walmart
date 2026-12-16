"use strict";

// No secrets in application state, URLs, HTML values, browser storage or the demo.
const integrations = (() => {
  const services = {
    ollama: ["本机 Ollama", "127.0.0.1:11434", "例如 qwen2.5:3b"],
    codex: ["ChatGPT 订阅"],
    openai: ["OpenAI", "api.openai.com", "填写支持 Responses API 的模型 ID"],
    deepseek: ["DeepSeek", "api.deepseek.com", "填写支持对话的模型 ID"],
  };
  const locked = () => offline || store.demo;
  const goSettings = () => link("nav", "API 与 AI 设置", "connections");
  const note = (id) => `<div id="${id}" class="connect-feedback" role="status"></div>`;
  function feedback(id, message, bad = false) {
    const box = $("#" + id);
    if (!box) return;
    box.textContent = message;
    box.classList.toggle("negative", bad);
  }
  const secret = (name, label, placeholder, disabled, required = true) =>
    `<label>${label}<input type="password" name="${name}" autocomplete="new-password" spellcheck="false" autocapitalize="none" maxlength="${name === "token" ? 8192 : 2048}" ${required ? "required" : ""} placeholder="${placeholder}" ${disabled ? "disabled" : ""}></label>`;
  function marketStatus() {
    if (offline) return pill("演示模式", "grey");
    if (store.demo) return pill("模拟店铺");
    if (store.marketplace?.verified) return pill("授权通过", "green");
    return store.ready ? pill("已配置", "blue") : pill("未连接");
  }
  function head(iconName, title, caption, status, color) {
    return `<div class="connection-heading">
      <span class="tile ${color}">${icon(iconName, 22)}</span>
      <div class="fill"><h2>${title}</h2><small>${caption}</small></div>${status}
    </div>`;
  }
  function active(kind, settings) {
    const wm = kind === "marketplace";
    const status = settings.verified
      ? "上次验证 " + localTime(settings.verified) + " CT"
      : "启动时已配置，尚未测试";
    const label = wm ? "Walmart US · 只读" : services[settings.provider][0] + " · " + settings.name;
    const next = wm || !R.products.length ? "data" : "ai";
    return `<div class="active-connection">
      <strong>${esc(label)}</strong><small>${status}</small>
      <p>${wm ? "授权测试不检查读取权限。请在数据中心分别预览商品、订单和 WFS 库存。" : "在广告分析中选择投放生成解读，也可用运营简报提问。不会自动发送店铺报表。"}</p>
      <div class="actions">
        ${btn("nav", next === "data" ? "去数据中心" : "去运营简报", "arrow", "primary", next)}
        ${wm ? "" : btn("nav", "AI 广告分析", "adAnalysis", "", "adAnalysis")}
        ${btn("connect-check", "重新测试", "sync", "", kind)}
        ${btn("connect-disconnect", wm ? "断开" : "停用", "", "link danger-link", kind)}
      </div>
    </div>`;
  }
  const edit = (label, body, current) =>
    current
      ? `<details class="connection-edit"><summary>${label}</summary>${body}</details>`
      : body;
  function marketCard() {
    const blocked = locked();
    const body = `<form id="connect-marketplace" class="connect-form" method="post" autocomplete="off">
      ${secret("client_id", "Client ID", "美国站卖家 Client ID", blocked)}
      ${secret("client_secret", "Client Secret", "请输入对应的 Client Secret", blocked)}
      <small>只验证卖家授权，不拉取订单，也不会改价或修改库存。</small>
      ${note("market-feedback")}
      ${
        offline
          ? btn("connect-guide", "查看授权步骤", "key", "connect-preview", "marketplace")
          : store.demo
            ? btn("newstore", "新建真实店铺后连接", "plus", "primary")
            : submit("测试并启用")
      }
    </form>`;
    return `<section class="panel connection-card" id="seller-connection">
      ${head("shop", "Walmart Marketplace", "美国站 · 商品、订单与 WFS 库存", marketStatus(), "blue")}
      ${store.marketplace ? active("marketplace", store.marketplace) : ""}
      ${edit("更换当前店铺的凭据", body, store.marketplace)}
    </section>`;
  }
  function modelFields(provider) {
    if (provider === "codex") return chatgptAccess.fields() + note("model-feedback");
    const [label, host, example] = services[provider],
      local = provider === "ollama",
      reuse = provider === store.model?.provider;
    return `<div class="service-host">${icon("shield", 15)} ${local ? "本机" : "官方接口"} · ${host}</div>
      ${local ? "" : secret("api_key", label + " API Key", reuse ? "留空沿用本店当前密钥" : "在此填写 " + label + " 的密钥", offline, !reuse)}
      <label>${local ? "本地模型" : "模型 ID"}
        <span class="model-input"><input name="name" autocomplete="off" spellcheck="false" maxlength="150" placeholder="${example}" required ${offline ? "disabled" : ""}>
        <button type="button" data-action="connect-list" ${offline ? "disabled" : ""}>${icon("sync", 15)}读取列表</button></span>
      </label>
      <div id="available-models"></div>
      ${
        local
          ? `<small>需要先启动 Ollama。${link("connect-download", "下载本地模型", "")}</small>`
          : `<label class="check"><input type="checkbox" name="confirm_cost" required ${offline ? "disabled" : ""}>同意向 ${label} 发送固定测试语句，可能产生 API 费用。测试不含店铺数据。</label>`
      }
      ${note("model-feedback")}
      ${offline ? btn("connect-guide", "查看模型接入步骤", "ai", "connect-preview", provider) : submit("测试并启用")}
    `;
  }
  function modelCard() {
    const m = store.model,
      provider = m?.provider || "ollama";
    const status = offline
      ? pill("演示模式")
      : m?.verified
        ? pill("测试通过", "green")
        : m
          ? pill("已配置", "blue")
          : pill("未启用");
    const form = `<form id="connect-model" method="post" class="connect-form" autocomplete="off">
        <div role="radiogroup" aria-label="AI 服务" class="service-options">${Object.entries(
          services,
        )
          .map(
            ([key, [label]]) =>
              `<label><input type="radio" name="provider" value="${key}" ${provider === key ? "checked" : ""}><span>${key === "openai" ? "OpenAI API" : label}</span></label>`,
          )
          .join("")}
        </div>
        <div id="model-fields" class="connect-form">${modelFields(provider)}</div>
      </form>`;
    return `<section class="panel connection-card" id="ai-connection">
      ${head("ai", "AI 模型", "广告分析与运营简报 · 按需调用", status, "purple")}
      ${m ? active("model", m) : ""}
      ${edit("更换模型或服务商", form, m)}
    </section>`;
  }
  function adsCard() {
    const account = store.advertising,
      blocked = locked(),
      lock = blocked ? "disabled" : "";
    const status = account
      ? pill("报表接口通过", "green")
      : offline
        ? pill("演示模式")
        : store.demo
          ? pill("模拟店铺")
          : pill("待授权", "orange");
    const form = `<form class="connect-form" id="connect-advertising" method="post" autocomplete="off">
      <div class="advertising-fields">
      ${field("Advertiser ID · 广告主", "advertiser_id", "", "text", lock + ' required inputmode="numeric" maxlength="18" pattern="[0-9]+" placeholder="广告账户的数字 ID"')}
      ${secret("consumer_id", "Consumer ID", "广告 API 的 Consumer ID", blocked)}
      ${field("Key Version · 密钥版本", "version", "1", "number", lock + ' required min="1" max="999999"')}
      ${secret("token", "Auth Token · Bearer Token", "由 Walmart Connect 签发", blocked)}
      <label>RSA 签名私钥 · PEM 文件<input type="file" name="private_key" accept=".pem,.key" ${lock} required></label>
      ${offline ? btn("connect-guide", "查看广告接入步骤", "key", "connect-preview", "advertising") : store.demo ? btn("newstore", "新建真实店铺后连接", "plus", "primary") : submit("测试并启用广告 API")}
      </div>${note("ads-feedback")}
    </form>`;
    return `<section id="ads-connection" class="panel connection-card">
      <div class="ads-connect-head">
        ${head("ads", "Walmart Connect · 广告 API", "Sponsored Search · 美国站合作伙伴签名授权", status, "orange")}
        <div class="actions">${link("connect-guide", "填写说明", "advertising")}${btn("adsimport", "导入广告报表", "upload")}</div>
      </div>
      ${
        account
          ? `<div class="active-connection">
      <strong>广告主尾号 ${esc(account.suffix)}　·　最新可用报表日 ${esc(account.latest)}</strong>
      <small>上次测试 ${localTime(account.verified)} CT。报表日期接口不验证广告主归属，点击「核验广告主」检查活动读取权限。</small>
      <div class="actions">${btn("connect-advertiser", "核验广告主", "shield", "primary")}${btn("connect-check", "重新测试", "sync", "", "advertising")}${btn("connect-disconnect", "断开", "", "link danger-link", "advertising")}</div></div>`
          : ""
      }
      ${edit("更换广告账户或凭据", form, account)}
      <small>测试仅读取最新可用报表日期。私钥只在本机签名。广告表现仍通过报表导入，不会自动调整投放。</small>
    </section>`;
  }
  function view() {
    if (!isAdmin()) return noData("仅管理员可管理连接");
    const message = offline
      ? "离线演示仅展示设置流程，不接收真实密钥。请在本地版用管理员账号配置。"
      : store.demo
        ? "这是模拟店铺，可先试用 AI。连接 Walmart 请新建真实店铺。"
        : `当前店铺为 ${esc(store.name)}（编号 ${store.id}）。请使用对应的美国站卖家凭据，其他店铺需单独连接。`;
    return `<div class="integration-page stack">
      ${hint(message + (offline ? " " + link("connect-guide", "如何启动本地版") : ""), offline || store.demo ? "amber" : "")}
      ${adsCard()}
      <div class="connection-grid">${marketCard()}${modelCard()}</div>
      <div class="connection-safety">${icon("shield", 17)}<span>退出工作台会结束本次 ChatGPT 授权。手填密钥仅保存在本机服务内存中，停止程序后清除。请勿将密钥写入报表或发到聊天中。</span></div>
    </div>`;
  }
  function guide(topic) {
    let title = "接入指南",
      text;
    const local = `<div><h2>本机 Ollama</h2><p>在运行 Harbor 的电脑上安装并启动 <a href="https://ollama.com/download" target="_blank" rel="noopener noreferrer">Ollama</a>，再点「下载本地模型」或「读取列表」。选择已安装的本机模型并测试。模型文件保留在 Ollama，停止 Harbor 不会删除它们。</p></div>`;
    const market = `<div><h2>Walmart Marketplace</h2><p>在 <a href="https://developer.walmart.com/" target="_blank" rel="noopener noreferrer">Walmart Developer Portal</a> 的美国站卖家账号中获取 Client ID 和 Client Secret，按需授予商品、订单和 WFS 库存的读取权限。不同卖家账号请分别新建店铺。</p><p>选择真实店铺，填写凭据并点「测试并启用」。授权通过后，到「数据中心」预览商品，再检查订单和库存。</p></div>`;
    const cloud = `<div><h2>OpenAI 与 DeepSeek</h2><p>在 <a href="https://platform.openai.com/" target="_blank" rel="noopener noreferrer">OpenAI</a> 或 <a href="https://platform.deepseek.com/" target="_blank" rel="noopener noreferrer">DeepSeek</a> 获取 API Key。选择对应的服务商，填写密钥，点「读取列表」或输入模型 ID。使用支持文本生成的模型。测试及正式提问都可能产生费用，聊天产品的订阅不等于 API 额度。</p><p>云端提问仅限管理员。默认发送问题和选定日期的全店汇总，可另选带临时编号的商品指标。请勿在问题中填写买家信息、凭据或其他敏感内容。</p></div>`;
    const launch = `<div><h2>启动本地版</h2><p>安装 Python 3.11 至 3.14，完整解压本地版。Windows 首次双击 launch.bat，Mac 首次双击 launch.command，以后双击桌面上的「Harbor 工作台」。Linux 在程序目录运行 sh launch.command。登录管理员账号后进入「API 与 AI 设置」。要停止后台服务，点击右上角头像，选择「退出工作台」。</p></div>`;
    const ads = `<div><h2>Walmart Connect · Sponsored Search</h2><p>美国站广告 API 获批后，从广告账户核对 Advertiser ID，从广告合作伙伴平台取得 Consumer ID、Auth Token 和 Key Version。选择与已登记公钥配对的未加密 RSA 私钥 PEM 文件。请勿填写 Marketplace 的 Client Secret。</p><p>点「测试并启用广告 API」只读取最新报表日期，验证通过后可另行核验广告主。核验会只读查询该账户的活动数量，不保存活动内容。若你的批准函提供其他认证方式，请暂用报表导入。</p><p>等待审批期间，去 Walmart Connect Ad Center 的 On-demand Reports 下载按天的 Item Performance，在「广告表现」点「导入广告报表」。</p></div>`;
    if (topic === "marketplace") text = market;
    else if (topic === "advertising") text = ads;
    else if (topic === "ollama") text = local;
    else if (topic === "codex") text = chatgptAccess.guide;
    else if (topic === "openai" || topic === "deepseek") text = cloud;
    else text = ads + market + chatgptAccess.guide + local + cloud;
    dialog(
      title,
      `<div class="stack guide-text">${offline ? launch : ""}${text}${hint("网页输入的连接信息仅进入本机服务内存。启动参数和环境变量仍可用，重启后会按启动配置重新读取。")}</div>`,
    );
  }
  function downloadDialog() {
    if (offline) return guide("ollama");
    dialog(
      "下载本地模型",
      `<form class="stack" id="connect-download">
      <p>请在本机安装并启动 <a href="https://ollama.com/download" target="_blank" rel="noopener noreferrer">Ollama</a>。本次只下载模型文件，完成后需测试并启用。</p>
      ${select(
        "模型",
        "name",
        [
          ["qwen2.5:3b", "Qwen2.5 3B · 约 2 GB"],
          ["qwen2.5:7b", "Qwen2.5 7B · 约 4.7 GB"],
        ],
        "qwen2.5:3b",
      )}
      <label class="check"><input type="checkbox" name="confirm_download" required>同意由本机 Ollama 联网下载所选模型并保存到本机，已确认有足够磁盘空间。</label>
      <div id="pull-status" aria-live="polite"></div>
      ${submit("开始下载")}<button type="button" id="pull-cancel" hidden>停止等待</button>
    </form>`,
    );
  }
  async function downloadModel(form) {
    const controller = new AbortController();
    const info = $("#pull-status"),
      cancel = $("#pull-cancel");
    const codex = form.dataset.codex === "true";
    const name = form.elements.name?.value;
    cancel.onclick = () => controller.abort();
    cancel.hidden = false;
    info.textContent = codex ? "正在下载官方 Codex 组件…" : "正在请求本机 Ollama 下载模型…";
    if (!codex) form.elements.name.disabled = true;
    form.elements.confirm_download.disabled = true;
    $("#modal .errorbox").textContent = "";
    try {
      const response = await api(
        path(codex ? "connections/codex/install" : "connections/download"),
        { name, confirm_download: form.elements.confirm_download.checked },
        controller.signal,
      );
      const reader = response.body.getReader(),
        decoder = new TextDecoder();
      let buffer = "",
        success = false;
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const events = buffer.split("\n");
        buffer = events.pop();
        for (const line of events) {
          if (!line) continue;
          const ev = JSON.parse(line);
          if (ev.status === "error") throw Error(ev.message);
          if (ev.status === "success") success = true;
          if (ev.status === "progress")
            info.textContent = `正在下载当前文件 · ${Math.floor((100 * ev.done) / ev.total)}%`;
          if (ev.status === "preparing") info.textContent = "正在准备或校验模型文件…";
          if (ev.status === "verifying") info.textContent = "正在核对 Codex 下载包和程序文件…";
        }
      }
      if (!success)
        throw Error(
          codex ? "未确认组件安装完成，请检查网络。" : "未确认下载完成，请读取本地模型列表核对。",
        );
      modal.close();
      if (codex) {
        toast("Codex 组件已安装，可以使用 ChatGPT 登录");
        return chatgptAccess.act("status");
      }
      $("#connect-model [name=name]").value = name;
      feedback("model-feedback", "已下载 " + name + "。点击「测试并启用」完成连接。");
    } catch (err) {
      info.textContent = "";
      if (controller.signal.aborted)
        throw Error(
          codex
            ? "已停止接收下载进度，请重新检查组件状态。"
            : "已停止等待，Ollama 可能仍在下载。请稍后读取模型列表核对。",
        );
      throw err;
    } finally {
      cancel.hidden = true;
      if (!codex) form.elements.name.disabled = false;
      form.elements.confirm_download.disabled = false;
    }
  }
  async function listModels() {
    if (offline) return;
    const form = $("#connect-model"),
      provider = form.elements.provider.value;
    const key = form.elements.api_key?.value || "";
    const button = form.querySelector("[data-action=connect-list]");
    const target = $("#available-models");
    if (provider !== "ollama" && !key && store.model?.provider !== provider)
      return feedback("model-feedback", "请先填写对应服务商的 API Key。", true);
    button.disabled = true;
    target.textContent = "";
    feedback("model-feedback", "正在读取可用模型…");
    try {
      const data = await api(path("connections/models"), { provider, api_key: key });
      if (!target.isConnected || (form.elements.api_key?.value || "") !== key) return;
      if (!data.models.length) {
        feedback(
          "model-feedback",
          provider === "ollama" ? "未找到本地模型，请先下载。" : "未找到可选模型，请核对账号权限。",
          true,
        );
        return;
      }
      target.innerHTML = select(
        "可用模型",
        "discovered",
        [["", "选择模型…"], ...data.models.map((name) => [name, name])],
        "",
      );
      if (data.models.length === 1) {
        form.elements.name.value = data.models[0];
        form.elements.discovered.value = data.models[0];
      }
      feedback("model-feedback", `已读取 ${data.models.length} 个模型，请选择支持文本问答的模型。`);
    } catch (err) {
      if (target.isConnected && (form.elements.api_key?.value || "") === key)
        feedback("model-feedback", err.message, true);
    } finally {
      button.disabled = false;
    }
  }

  function confirmChange(kind, action) {
    const wm = kind === "marketplace",
      ads = kind === "advertising",
      item = store[kind];
    if (!item || offline) return;
    const off = action === "disconnect",
      cloud = kind === "model" && item.provider !== "ollama";
    const title = ads
      ? "Walmart Connect · 尾号 " + item.suffix
      : wm
        ? "Walmart Marketplace"
        : services[item.provider][0] + " · " + item.name;
    const message =
      item.provider === "codex"
        ? off
          ? "结束当前店铺的 Codex 登录。店铺数据和本店记忆都会保留，下次使用需重新授权。"
          : "将向 Codex 发送「请只回复 OK。」并使用当前账户的 Codex 用量，测试不含店铺数据。"
        : off
          ? "仅停止当前店铺使用该连接。已导入的数据和本地模型文件会保留，服务商端的密钥不会被撤销。" +
            (item.startup ? "下次启动会重新读取启动配置。" : "")
          : ads
            ? "只读取最新可用报表日期，不导入广告表现。"
            : wm
              ? "将重新向沃尔玛请求授权令牌，不拉取业务数据。"
              : "将向当前模型发送固定测试语句，不包含店铺数据。" +
                (cloud ? "此次请求可能产生 API 费用。" : "");
    dialog(
      off ? "停止连接" : "重新测试",
      `<form id="connect-change" class="stack" data-kind="${kind}" data-change="${action}">
      <b>${esc(store.name)} · ${esc(title)}</b><p>${message}</p>${submit(off ? "确认停止" : "确认测试")}
    </form>`,
    );
  }
  async function submitForm(form) {
    if (offline || !isAdmin()) throw Error("请在本地版使用管理员账号配置。");
    if (form.id === "connect-download") return downloadModel(form);
    const existing = form.id === "connect-change";
    const kind = existing ? form.dataset.kind : form.id.slice("connect-".length);
    const wm = kind === "marketplace",
      ads = kind === "advertising",
      action = existing ? form.dataset.change : "enable";
    const payload = { action };
    if (!existing) {
      if (ads) {
        const file = form.elements.private_key.files[0];
        if (!file || file.size > 32768)
          return feedback("ads-feedback", "请选择 32 KB 以内的 RSA 私钥 PEM 文件。", true);
        for (const key of ["advertiser_id", "consumer_id", "token", "version"])
          payload[key] = form.elements[key].value;
        form.elements.private_key.value = "";
        for (const input of form.querySelectorAll("input[type=password]")) input.value = "";
        payload.private_key = await file.text();
      } else if (wm) {
        payload.client_id = form.elements.client_id.value;
        payload.client_secret = form.elements.client_secret.value;
      } else {
        payload.provider = form.elements.provider.value;
        payload.name = form.elements.name.value;
        if (payload.provider === "codex") payload.binding = chatgptAccess.binding();
        else payload.api_key = form.elements.api_key?.value || "";
        payload.confirm_cost = !!form.elements.confirm_cost?.checked;
      }
      for (const input of form.querySelectorAll("input[type=password]")) input.value = "";
      if (form.elements.confirm_cost) form.elements.confirm_cost.checked = false;
    } else if (kind === "model" && action === "check") {
      payload.provider = store.model.provider;
      payload.name = store.model.name;
      payload.confirm_cost = true;
    }
    if (existing && kind === "model" && store.model?.binding) payload.binding = store.model.binding;
    const output = ads ? "ads-feedback" : wm ? "market-feedback" : "model-feedback";
    const current = store;
    if (!existing)
      feedback(
        output,
        ads
          ? "正在读取广告报表日期…"
          : wm
            ? "正在验证美国站授权…"
            : "正在发送测试语句，首次加载模型可能较慢…",
      );
    try {
      const status = await api(path("connections/" + kind), payload);
      if (store !== current) return;
      if (action === "verify_advertiser") {
        modal.close();
        return dialog(
          "核验结果",
          hint(
            status.campaigns
              ? `广告主尾号 ${esc(status.suffix)}，成功读取 ${num(status.campaigns)} 个活动，仅统计数量。`
              : "接口返回空列表，暂时无法确认广告主归属。请核对 ID 或活动读取权限。",
            status.campaigns ? "" : "amber",
          ),
        );
      }
      Object.assign(store, status);
      if (wm) salesBoard.clear();
      else modelAnswer = "";
      modal.close();
      paint();
      toast(
        action === "disconnect"
          ? "本次运行已停止连接"
          : ads
            ? "已读到最新报表日期，可继续核验广告主"
            : wm
              ? "美国站授权通过，请在数据中心核对读取权限"
              : "模型测试通过，可用于广告分析和运营简报",
      );
    } catch (err) {
      if (existing || store !== current) throw err;
      feedback(output, err.message + (store[kind] ? " 原连接未更改。" : ""), true);
    }
  }
  function act(k, v) {
    if (!isAdmin()) return;
    if (k === "connect-guide") return guide(v);
    if (k.startsWith("connect-codex-")) return chatgptAccess.act(k.slice("connect-codex-".length));
    if (k === "connect-advertiser" && store.advertising)
      return dialog(
        "核验广告主",
        `<form id="connect-change" class="stack" data-kind="advertising" data-change="verify_advertiser"><p>将只读查询尾号 ${esc(store.advertising.suffix)} 的广告活动，仅显示数量，不写入报表。</p>${submit("确认核验")}</form>`,
      );
    if (k === "connect-list") return listModels();
    if (k === "connect-download") return downloadDialog();
    if (k === "connect-check") return confirmChange(v, "check");
    if (k === "connect-disconnect") return confirmChange(v, "disconnect");
  }
  function question() {
    const m = store.model;
    if (!m)
      return hint(
        "当前使用本机规则。" +
          (isAdmin() ? "可前往 " + goSettings() + " 启用模型问答。" : "模型问答由管理员配置。"),
      );
    const cloud = m.provider !== "ollama";
    return `<form id="ask" class="stack" autocomplete="off">
      <div class="row wrap"><h2>AI 问答</h2>${pill(services[m.provider][0] + " · " + m.name, cloud ? "purple" : "blue")}<div class="fill"></div>${isAdmin() ? goSettings() : ""}</div>
      ${field("提问", "question", "", "text", 'required maxlength="300" placeholder="哪些商品值得优先复盘？"')}
      ${
        cloud
          ? `<small>默认发送问题原文、日期和全店汇总，不发送订单行与买家资料。请勿在问题中填写敏感信息。</small>
        <label class="check"><input type="checkbox" name="details">附上销售额前 40 个商品的销售、利润、广告和库存指标，使用临时编号代替 SKU</label>
        <label class="check"><input type="checkbox" name="confirm_cloud" required>同意本次向 ${m.provider === "codex" ? "OpenAI 发送上述数据并使用 Codex 用量" : services[m.provider][0] + " 发送上述数据并承担可能的 API 费用"}</label>`
          : "<small>仅请求本机 Ollama，使用本店当期汇总与销售额前 40 个 SKU 的指标。</small>"
      }
      ${submit(cloud ? "发送给 " + services[m.provider][0] : "向本机模型提问")}
    </form><div class="answer" aria-live="polite">${esc(modelAnswer)}</div>`;
  }
  async function ask(form) {
    const m = store.model;
    const body = {
      days,
      end,
      question: form.elements.question.value,
      provider: m.provider,
      name: m.name,
      binding: m.binding,
      confirm_cloud: !!form.elements.confirm_cloud?.checked,
      details: !!form.elements.details?.checked,
    };
    if (form.elements.confirm_cloud) form.elements.confirm_cloud.checked = false;
    return api(path("ask"), body);
  }
  document.addEventListener("change", ({ target: el }) => {
    if (el.closest("#connect-model") && el.name === "provider")
      $("#model-fields").innerHTML = modelFields(el.value);
    if (el.name === "discovered" && el.value) $("#connect-model [name=name]").value = el.value;
    if (el.closest("#codex-access") && el.name === "name")
      el.form.elements.confirm_cost.checked = false;
    if (el.closest("#ask") && el.name === "details") el.form.elements.confirm_cloud.checked = false;
  });
  document.addEventListener("input", ({ target: el }) => {
    if (el.closest("#ask") && el.name === "question" && el.form.elements.confirm_cloud)
      el.form.elements.confirm_cloud.checked = false;
    if (el.closest("#connect-model") && el.name === "api_key") {
      $("#available-models").textContent = "";
      feedback("model-feedback", "");
      el.form.elements.confirm_cost.checked = false;
    }
  });
  return { view, act, marketStatus, question, ask, submitForm };
})();
