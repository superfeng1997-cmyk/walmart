"use strict";

// Real rules are stored by the local service. The standalone sample deliberately
// keeps only an in-memory list so no seller text ends up in browser storage.
const adMemory = (() => {
  const focuses = {
    overview: "综合诊断",
    cost: "控制花费",
    growth: "放量机会",
    terms: "关键词优化",
  };
  const scopes = { all: "全部广告分析", ...focuses };
  const example = "新品上架前 14 天先观察，核实归因窗口和库存后再建议否词。";
  function command(text) {
    const input = text.trim();
    const explicit = input.match(/^(?:请|请帮我|帮我)?记住\s*[:：，,]\s*([\s\S]*)$/);
    if (explicit || /[?？]$/.test(input)) return explicit;
    return input.match(/^(?:请|请帮我|帮我)?记住(?!了|吗|没|过)\s*(\S[\s\S]+)$/);
  }
  const rules = () => R.adMemory.items;
  const get = (id) => rules().find((r) => r.id === id);
  const enabled = () => rules().filter((r) => r.enabled);
  const chars = (list) => list.reduce((sum, r) => sum + (r.enabled ? Array.from(r.text).length : 0), 0);

  function applicable(focus, provider) {
    return enabled().filter(
      (r) => (r.focus === "all" || r.focus === focus) && (!r.local_only || provider === "ollama"),
    );
  }
  const ids = (focus, provider) => applicable(focus, provider).map((r) => r.id);
  const button = () => btn("analysis-memory", "本店记忆 · " + enabled().length, "pin", "am-button");
  const tag = (r) =>
    pill(scopes[r.focus], "blue") + (r.local_only ? pill("仅本机 Ollama", "purple") : "");
  const details = (list) =>
    `<ol class="am-plain">${list.map((r) => `<li>${esc(r.text)}</li>`).join("")}</ol>`;

  function preview(focus, provider, use = true) {
    const list = applicable(focus, provider);
    if (!rules().length) return "";
    const hidden =
      provider !== "ollama" && enabled().some((r) => r.local_only && ["all", focus].includes(r.focus));
    return `<section class="am-preview" id="am-preview">
        ${
          list.length
            ? `<label class="check"><input type="checkbox" name="use_memories" ${use ? "checked" : ""}>本次解读和追问使用 ${list.length} 条本店记忆</label>
          <details><summary>查看适用的记忆原文</summary>${details(list)}</details>`
            : "<small>当前分析重点和模型没有适用的记忆。</small>"
        }
        ${hidden ? "<small>已排除仅限本机的记忆。</small>" : ""}
      </section>`;
  }

  function revoked(a) {
    return a.memoryIds.some((id) => !get(id));
  }
  function context(a) {
    if (revoked(a)) return "";
    const original = a.memoryIds.map(get);
    const extra = ids(a.focus, a.request?.provider).filter((id) => !a.memoryIds.includes(id));
    if (!original.length && !extra.length) return "";
    return `<div class="am-context">
      ${original.length ? `<details><summary>${icon("pin", 15)}${a.request ? "本次已带入" : "示例所选"} ${original.length} 条本店记忆</summary>${details(original)}</details>` : ""}
      ${extra.length ? `<small>另有 ${extra.length} 条可用于下次解读。</small>` : ""}
    </div>`;
  }

  function manager() {
    const list = rules();
    dialog(
      "本店记忆",
      `<section class="am-manager stack">
      <div class="am-heading"><div><strong>${esc(store.name)}</strong>
        <small>已保存 ${list.length}/20 条 · 启用 ${enabled().length} 条 · ${num(chars(list))}/2,000 字</small></div>
        ${btn("analysis-memory-add", "新增记忆", "plus", "primary")}</div>
      <p>每次生成解读时，按分析重点自动带入已启用的规则。正在进行的对话沿用首次解读的选择。</p>
      ${offline ? hint("离线示例只在当前页面保留。启动本地版后，重启或重新登录仍可使用。") : ""}
      ${
        list.length
          ? `<div class="am-items">${list
              .map(
                (r) => `<article class="am-card ${r.enabled ? "" : "am-inactive"}">
        <div class="row wrap">${tag(r)}<div class="fill"></div>${r.enabled ? pill("已启用", "green") : pill("已停用")}</div>
        <p>${esc(r.text)}</p>
        <div class="am-actions">${btn("analysis-memory-edit", "编辑", "edit", "link", r.id)}
        ${link("analysis-memory-toggle", r.enabled ? "停用" : "启用", r.id)}
        ${link("analysis-memory-delete", "删除", r.id)}</div>
      </article>`,
              )
              .join("")}</div>`
          : `<div class="am-empty">${icon("pin", 22)}
        <h2>把常用的判断标准教给 AI</h2><p>${example}</p>
        ${btn("analysis-memory-example", "用这条示例试试", "plus")}</div>`
      }
      <small>可以在对话里输入“记住：”加上规则，或从一条问答中选取内容保存。记忆只用于本店广告解读，不会自动改变筛查指标或修改投放。</small>
    </section>`,
      true,
    );
  }

  function editor(text = "", rule = null, source = "manager") {
    dialog(
      rule ? "编辑本店记忆" : "保存到本店记忆",
      `<form id="analysis-memory-save" data-id="${rule?.id || ""}" data-source="${source}" autocomplete="off" class="am-editor stack">
      <div class="row wrap">${icon("pin", 17)}<strong>${esc(store.name)}</strong>${pill(offline ? "临时示例" : "保存在本机", "blue")}</div>
      <label>希望 AI 记住什么？
        <textarea name="text" id="am-text" rows="4" required maxlength="300" placeholder="${example}">${esc(text)}</textarea>
      </label>
      <div class="am-editor-hint"><small>请保留长期适用的规则，去掉临时编号和敏感信息。</small><small id="am-length">${text.length}/300</small></div>
      ${text.length > 300 ? hint("这段回答超过 300 字。请删去不需要的部分，或返回选中一句再保存。", "amber") : ""}
      ${select("适用范围", "focus", Object.entries(scopes), rule?.focus || "all")}
      <label class="check"><input name="local_only" type="checkbox" ${rule?.local_only ? "checked" : ""}>仅限本机 Ollama 使用</label>
      <small>${offline ? "此处只演示操作，刷新页面后重置。" : "保存时不调用模型。下次生成解读时自动带入已启用的记忆。使用云模型时，确认发送后服务商会收到所选记忆原文。"}</small>
      ${rule && !rule.enabled ? hint("这条记忆已停用，编辑后仍需手动启用。") : ""}
      <div class="am-form-actions">${btn(source === "manager" ? "analysis-memory" : "close", "取消")}${submit(rule ? "保存修改" : "保存记忆")}</div>
    </form>`,
    );
    $("#am-text").focus();
  }

  function removeDialog(rule) {
    dialog(
      "删除这条记忆？",
      `<form id="analysis-memory-remove" class="am-editor stack" data-id="${rule.id}">
      <p>${esc(rule.text)}</p>
      <small>删除后，新的分析不会再使用它。已经生成的问答和下载文件仍会保留。</small>
      <div class="am-form-actions">${btn("analysis-memory", "取消")}${submit("确认删除")}</div>
    </form>`,
    );
  }

  function demoChange(change) {
    const { action, id } = change;
    const items = rules().slice(),
      version = R.adMemory.version + 1;
    const index = items.findIndex((r) => r.id === id);
    if (action === "delete") items.splice(index, 1);
    else {
      const r =
        action === "toggle" ? { ...items[index], enabled: !items[index].enabled } : { ...change.rule };
      if (
        items.some(
          (other, i) =>
            i !== index && r.text.toLowerCase() === other.text.toLowerCase() && r.focus === other.focus,
        )
      )
        throw Error("相同范围已有这条记忆，请直接编辑或启用。");
      r.id = "demo" + version;
      if (index < 0) items.push(r);
      else items[index] = r;
    }
    if (items.length > 20) throw Error("每家店最多保存 20 条记忆。");
    if (chars(items) > 2000) throw Error("启用的记忆合计最多 2,000 字，请精简或停用部分内容。");
    return { items, version };
  }

  async function commit(s, change, source = "manager") {
    const request = { ...change, version: R.adMemory.version };
    const saved = offline ? demoChange(request) : await api(path("ad-memory"), request);
    if (s.report !== R || s.shop !== store || page !== "adAnalysis") return;
    R.adMemory = saved;
    if (offline) offline.base.adMemory = saved;
    if (source === "command" && s.answer) s.answer.draft = "";
    const scroll = $(".ac-thread")?.scrollTop;
    paint();
    if ($(".ac-thread")) $(".ac-thread").scrollTop = scroll || 0;
    if (source === "manager") manager();
    else {
      modal.close();
      if (source === "command") adChat.focusLatest();
    }
    const status =
      change.action === "delete"
        ? "记忆已删除"
        : change.action === "toggle"
          ? "已更新记忆状态"
          : offline
            ? "已保存到本次演示，刷新后重置"
            : change.rule.enabled
              ? "已记住，下次符合条件的解读会自动使用"
              : "已保存，当前停用";
    toast(status);
  }
  async function submitForm(s, form) {
    const id = form.dataset.id;
    if (form.id === "analysis-memory-remove") return commit(s, { action: "delete", id });
    const data = new FormData(form);
    const text = String(data.get("text") || "")
      .replace(/\r?\n/g, " ")
      .trim();
    if (!text || text.length > 300) throw Error("请将记忆整理为 1 至 300 字。");
    if (/[\[［]\s*a\s*\d{2}\s*[\]］]/i.test(text))
      throw Error("投放编号仅在本次解读有效，请改写成下次也适用的规则。");
    if (
      /PRIVATE KEY-----|\bsk-[\w-]{14,}|\bbearer\s+\S{8,}|(?:api[ _-]?key|access[ _-]?token|client[ _-]?secret|密码|密钥)\s*[:=：]\s*\S+/i.test(
        text,
      )
    )
      throw Error("请移除密码、密钥或授权信息后再保存。");
    const rule = {
      text,
      focus: data.get("focus"),
      local_only: data.has("local_only"),
      enabled: id ? get(id).enabled : true,
    };
    if (id && Object.entries(rule).every(([k, v]) => get(id)[k] === v)) return manager();
    return commit(s, id ? { action: "edit", id, rule } : { action: "add", rule }, form.dataset.source);
  }

  async function act(s, key, value) {
    switch (key) {
      case "analysis-memory":
        return manager();
      case "analysis-memory-add":
        return editor();
      case "analysis-memory-example":
        return editor(example);
      case "analysis-memory-edit":
        return editor(get(value).text, get(value));
      case "analysis-memory-delete":
        return removeDialog(get(value));
      case "analysis-memory-toggle":
        waiting = true;
        try {
          return await commit(s, { action: "toggle", id: value });
        } finally {
          waiting = false;
        }
      case "analysis-memory-answer":
        return editor(adChat.excerpt(s.answer, +value), null, "answer");
      case "analysis-memory-draft":
        return editor(command(s.answer.draft)?.[1] ?? s.answer.draft, null, "command");
      case "analysis-memory-question": {
        const raw = s.answer.turns[+value].question;
        const selected = window.getSelection()?.toString().trim();
        const text = selected && raw.includes(selected) ? selected : raw;
        return editor(command(text)?.[1] ?? text, null, "question");
      }
    }
  }

  // A "记住：" command has no model request. The seller reviews the actual
  // words first. Normal questions retain the existing per-send cloud consent.
  function syncCommand(form) {
    const save = !!command(form.elements.question.value);
    if (form.classList.contains("am-command") === save) return;
    form.classList.toggle("am-command", save);
    const confirm = form.elements.confirm_cloud;
    if (confirm) {
      confirm.disabled = save;
      confirm.checked = false;
    }
    form.querySelector(".primary span").textContent = save ? "保存记忆" : "发送追问";
  }
  document.addEventListener("input", ({ target }) => {
    if (target.id === "am-text") $("#am-length").textContent = target.value.length + "/300";
    if (target.id === "analysis-question") syncCommand(target.form);
  });
  document.addEventListener("change", ({ target }) => {
    const form = target.closest("#analysis-ask");
    if (!form) return;
    if (target.name === "use_memories") form.dataset.useMemory = String(target.checked);
    if (target.name === "focus" && $("#am-preview")) {
      const use = form.dataset.useMemory !== "false";
      $("#am-preview").outerHTML = preview(target.value, store.model.provider, use);
    }
    if (["focus", "use_memories", "share_terms"].includes(target.name) && form.elements.confirm_cloud)
      form.elements.confirm_cloud.checked = false;
  });
  document.addEventListener(
    "close",
    ({ target }) => {
      if (target.id === "modal" && !target.open && target.querySelector(".am-manager,.am-editor"))
        target.replaceChildren();
    },
    true,
  );
  return { focuses, ids, button, command, editor, preview, context, revoked, act, submitForm };
})();
