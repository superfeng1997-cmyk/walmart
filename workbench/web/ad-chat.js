"use strict";

// The full transcript belongs to this analysis in memory only. The local service
// returns a separate, signed excerpt for the next call to the same model.
const adChat = (() => {
  const ref = (i) => "[A" + String(i + 1).padStart(2, "0") + "]";
  const starters = ["为什么优先处理这组？", "参考 CPC 怎么算？", "接下来 7 天怎么复盘？"];

  function start(rows, focus, request, reply, provider) {
    return {
      rows,
      focus,
      provider,
      model: request ? provider + " · " + request.name : "离线示例 · 未调用 AI",
      request: request && { ...request, confirm_cloud: false },
      memoryIds: request?.memory_ids ?? adMemory.ids(focus, "demo"),
      conversation: reply?.conversation,
      turns: [{ question: request?.question || "", answer: reply?.answer ?? example(rows) }],
      draft: "",
    };
  }

  // A small guided exercise for the standalone demo, never a fallback for failed AI requests.
  function example(rows, question = "", previous = "") {
    const g = R.adGoals;
    const explicit = question.match(/\[A(\d{2})\]/i);
    const id = explicit || previous.match(/\[A(\d{2})\]/i);
    const topic = question.split("」").at(-1).trim();
    const cpc = /cpc|点击成本|竞价/i.test(topic);
    const i = id
      ? Number(id[1]) - 1
      : cpc
        ? Math.max(
            0,
            rows.findIndex((r) => r.reference != null),
          )
        : 0;
    const r = rows[i];
    if (!r) return "这个编号不在本次样本中，请从「引用投放」选择要查看的编号。";
    const facts = `${ref(i)} 有 ${num(r.clicks)} 次点击，花费 ${usd(r.spend)}，归因销售额 ${usd(r.attributed)}。`;
    const reason = {
      high: `ACOS 为 ${ratio(r.spend, r.attributed)}，高于 ${num(g.target_bp / 100)}% 的目标。先核对归因是否完整，再评估点击成本。`,
      zero: `点击已达到 ${num(g.min_clicks)} 次的门槛，暂时没有归因销售，无法计算 ACOS。先等归因窗口结束，再核对搜索词和商品转化。`,
      low: `点击尚未达到 ${num(g.min_clicks)} 次的门槛，建议继续观察。`,
      good: `ACOS 为 ${ratio(r.spend, r.attributed)}，已达标。考虑放量前，先复核可售库存和单件利润。`,
      check: "数据有待核实，请逐项核对报表中的分组、点击和销售记录。",
      idle: "当前没有花费，请检查报表时间和投放状态。",
    }[r.kind];
    if (!question) {
      const review = rows.filter((r) => r.review);
      const lead = review.length
        ? `本次 ${rows.length} 组样本中，有 ${review.length} 组需复核。先看其中花费最高的一组。`
        : `本次 ${rows.length} 组样本中，暂未发现高点击无归因或 ACOS 超标的投放。`;
      return lead + "\n" + facts + reason;
    }
    if (/复盘|复查|几天|7\s*天|计划/.test(topic))
      return `先记录 ${ref(i)} 的基准数据，下一周沿用相同报表和归因窗口。\n第 1 天核实库存、发布状态和广告覆盖。第 3 天观察点击量和 CPC。第 7 天复查归因销售额和 ACOS。归因尚未结束时，等数据补齐再判断。`;
    if (cpc)
      return r.reference == null
        ? facts + reason + " 当前缺少计算参考 CPC 的条件。"
        : `${ref(i)} 的实际平均 CPC 为 ${usd(r.spend)} ÷ ${num(r.clicks)} = ${usd(r.cpc)}。\n按目标 ACOS 计算，参考平均 CPC 为 ${usd(r.attributed)} × ${num(g.target_bp / 100)}% ÷ ${num(r.clicks)} ≈ ${usd(r.reference)}。这个估算假设销售额和点击量不变，不能直接用作竞价。`;
    if (/优先|先看|为什么|原因|acos|归因|花费|点击/i.test(topic) || explicit) return facts + reason;
    return "离线示例只演示投放优先级、ACOS、参考 CPC 和复盘步骤。可以试试下方的快捷问题，或在本地版连接模型后自由追问。";
  }

  function message(a, turn, i) {
    const text = esc(turn.answer).replace(/\[A(\d{2})\]/g, (id, n) => {
      const row = a.rows[Number(n) - 1];
      return row ? link("analysis-detail", id + " " + row.title, row.id) : id;
    });
    return `${turn.question ? `<div class="am-question"><div class="ac-user" aria-label="我的问题">${esc(turn.question)}</div>${btn("analysis-memory-question", "记住这条", "pin", "link", i)}</div>` : ""}
      <div class="ac-response"><span class="ac-mark">${icon("ai", 18)}</span>
        <div><div class="ac-name">${a.request ? "AI" : "示例"} · ${i ? "回答 " + i : "首次解读"}
          <button type="button" class="link" data-action="analysis-quote" data-v="${i}" title="选中一句话后引用，默认引用回答开头的 100 字">引用回答</button>
          ${btn("analysis-memory-answer", "存为记忆", "pin", "link", i)}
          ${a.request && i > 0 && i < a.turns.length - 3 ? "<small>较早问答，下次追问时请手动引用</small>" : ""}</div>
        <div class="aa-answer">${text}</div></div>
      </div>`;
  }

  function composer(a) {
    if (adMemory.revoked(a))
      return hint("本轮使用的记忆已更改，已停止追问。可下载当前对话，再重新生成解读。", "amber");
    const cloud = a.request && a.request.provider !== "ollama";
    const save = !a.sending && !!adMemory.command(a.draft);
    const memoryNotice = a.memoryIds.length ? "、" + a.memoryIds.length + " 条本店记忆原文" : "";
    const notice = a.request
      ? "每次追问附带报表指标" +
        memoryNotice +
        "、首次解读和最近 3 轮问答" +
        (a.request.share_terms ? "，含所选词原文" : "") +
        "。请勿填写密钥。"
      : "示例按本机规则回答，连接模型后可自由追问。";
    return `<form id="analysis-chat" class="${save ? "am-command" : ""}" autocomplete="off">
      <div class="ac-shortcuts">${starters.map((q, i) => btn("analysis-suggest", q, "", "", i)).join("")}
        ${btn("analysis-memory-draft", "记住规则", "pin")}</div>
      <div class="ac-write">
        <textarea name="question" id="analysis-question" required maxlength="300" rows="2" aria-label="针对解读追问" aria-describedby="ac-notice" placeholder="继续追问，或输入「记住：」加上你希望下次沿用的规则…" ${a.sending ? "disabled" : ""}>${esc(a.sending ? "" : a.draft)}</textarea>
        <div class="ac-controls">
          <select id="analysis-insert" aria-label="引用投放编号" title="在问题中插入投放编号" ${a.sending ? "disabled" : ""}>${opts([["", "引用投放"], ...a.rows.map((r, i) => [ref(i), ref(i) + " " + r.title + " · " + r.context])], "")}</select>
          <span class="fill"></span><small class="ac-keys">Enter 发送 · Shift + Enter 换行</small>
          <small id="analysis-length">${a.sending ? 0 : a.draft.length}/300</small>
          <button type="submit" class="primary" ${a.sending ? "disabled" : ""}><span>${a.sending ? "回答中…" : save ? "保存记忆" : "发送追问"}</span>${icon("arrow", 16)}</button>
        </div>
      </div>
      ${a.error ? `<div class="errorbox" role="alert">${esc(a.error)}</div>` : ""}
      <small class="am-local" role="status">确认后保存到本店，供下次解读使用。本次不发送给模型。</small>
      ${cloud ? `<label class="check"><input type="checkbox" name="confirm_cloud" required ${a.sending || save ? "disabled" : ""}>同意本次向 ${esc(a.provider)} 发送追问、报表指标${memoryNotice}、首次解读和最近 3 轮问答${a.request.share_terms ? "（含所选词原文）" : ""}，${a.request.provider === "codex" ? "并使用 Codex 用量" : "并承担可能的 API 费用"}</label>` : ""}
      <small id="ac-notice">${cloud ? "请勿填写密钥。" : notice}对话仅留在当前页面，离开或切换分析范围前可下载保存。</small>
    </form>`;
  }

  function render(a, scope, focus) {
    return `<section class="panel box aa-reply" aria-label="AI 解读与追问">
      <div class="ac-head"><div class="row wrap">${icon("ai", 21)}<h2>AI 解读 · ${esc(focus)}</h2>${pill(a.model, a.request ? "purple" : "blue")}</div>
        <div class="row wrap">${adMemory.button()}${btn("analysis-text", "下载对话", "download")}${link("analysis-clear", "清空对话")}</div>
      </div>
      <div class="ac-scope"><small>${esc(scope)} · 目标 ACOS ${num(R.adGoals.target_bp / 100)}%</small>
        <details><summary>查看 ${a.rows.length} 组投放</summary>
          <div class="aa-refs">${a.rows.map((r, i) => btn("analysis-detail", ref(i) + " " + r.title, "", "", r.id)).join("")}</div>
        </details>
      </div>
      ${adMemory.context(a)}
      <div class="ac-thread" role="log" aria-label="解读与问答记录" tabindex="0">
        ${a.turns.map((t, i) => message(a, t, i)).join("")}
        ${a.sending ? `<div class="ac-user">${esc(a.sending)}</div><div class="ac-working" role="status">${icon("ai", 18)}正在结合首次解读和投放数据回答…</div>` : ""}
      </div>
      ${composer(a)}
    </section>`;
  }

  function insert(text) {
    const input = $("#analysis-question");
    if (!input || input.disabled) return;
    if (
      input.value.length - (input.selectionEnd - input.selectionStart) + text.length >
      input.maxLength
    ) {
      toast("插入后会超过 300 字，请先精简问题。", true);
      return;
    }
    input.setRangeText(text, input.selectionStart, input.selectionEnd, "end");
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.focus();
  }
  function excerpt(a, index) {
    // Use raw model text, not the local SKU/title expanded in a reference link.
    const raw = a.turns[index].answer.replace(/\r\n?/g, "\n");
    const selection = window.getSelection();
    const el = $$(".aa-answer")[index];
    let text = raw;
    if (
      selection?.rangeCount &&
      el.contains(selection.anchorNode) &&
      el.contains(selection.focusNode)
    ) {
      const fragment = selection.getRangeAt(0).cloneContents();
      for (const button of fragment.querySelectorAll("[data-action=analysis-detail]")) {
        const alias = a.rows.findIndex((r) => r.id === Number(button.dataset.v));
        if (alias >= 0) button.replaceWith(ref(alias));
      }
      const selected = fragment.textContent.trim();
      if (selected && raw.includes(selected)) text = selected;
    }
    return text.trim();
  }
  function quote(a, index) {
    const text = excerpt(a, index);
    const part = Array.from(text).slice(0, 100).join("");
    insert(`你提到「${part}${text.length > part.length ? "…" : ""}」\n`);
  }
  function focusLatest() {
    const thread = $(".ac-thread");
    if (!thread) return;
    // Start at the beginning of a long reply, keeping short replies anchored at the bottom.
    const latest = thread.lastElementChild;
    thread.scrollTop = Math.min(
      thread.scrollHeight - thread.clientHeight,
      thread.scrollTop +
        latest.getBoundingClientRect().top -
        thread.getBoundingClientRect().top -
        12,
    );
    $("#analysis-question")?.focus({ preventScroll: true });
  }
  async function send(a, form, refresh) {
    if (!a || a.sending) return;
    const question = form.elements.question.value.trim();
    if (!question) throw Error("请输入追问内容。");
    const consent = form.elements.confirm_cloud;
    const confirmed = !!consent?.checked;
    if (consent) consent.checked = false;
    if (a.request && a.request.provider !== "ollama" && !confirmed)
      throw Error(
        a.request.provider === "codex"
          ? "请确认本次追问的数据范围和 Codex 用量。"
          : "请确认本次追问的数据范围和云端费用。",
      );
    a.sending = question;
    a.error = "";
    refresh();
    try {
      const result = a.request
        ? await api(path("ad-analysis"), {
            ...a.request,
            question,
            confirm_cloud: confirmed,
            conversation: a.conversation,
          })
        : { answer: example(a.rows, question, a.turns.at(-1).answer) };
      if (a.request && !result.conversation) throw Error("对话信息已失效，请重新生成解读。");
      a.turns.push({ question, answer: result.answer });
      a.conversation = result.conversation;
      a.draft = "";
    } catch (error) {
      a.draft = question;
      a.error = error.message;
    } finally {
      a.sending = "";
      refresh();
    }
  }
  document.addEventListener("keydown", (e) => {
    if (
      e.target.id !== "analysis-question" ||
      e.key !== "Enter" ||
      e.shiftKey ||
      e.isComposing ||
      e.keyCode === 229
    )
      return;
    e.preventDefault();
    if (!waiting && !e.repeat) e.target.form.requestSubmit();
  });
  document.addEventListener("change", ({ target }) => {
    if (target.id !== "analysis-insert") return;
    if (target.value && !waiting) insert(target.value + " ");
    target.value = "";
  });
  return {
    start,
    render,
    send,
    ref,
    focusLatest,
    quote,
    excerpt,
    suggest: (i) => insert(starters[i]),
    insert,
  };
})();
