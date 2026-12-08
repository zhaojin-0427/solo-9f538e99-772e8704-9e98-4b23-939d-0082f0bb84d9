/* 分式方程演算页 */
(function () {
  const app = document.getElementById("app");
  const AID = Number(app.dataset.aid);
  const READONLY = app.dataset.readonly === "1";
  let TREE = null;
  let RO = READONLY; // 交卷后当前会话也变为只读
  let flash = null; // {text, good}

  async function post(path, body) {
    const res = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    return res.json();
  }

  async function refresh() {
    const res = await fetch(`/api/attempts/${AID}/tree`);
    TREE = await res.json();
    RO = READONLY || !!TREE.attempt.submitted;
    render();
  }

  function esc(s) {
    const d = document.createElement("div");
    d.textContent = String(s == null ? "" : s);
    return d.innerHTML;
  }

  const STATUS_ICON = { valid: "✔", invalid: "✘", stale: "⟳" };
  const ANS_TYPE_LABEL = {
    finite: "具体解",
    empty: "无解（空集）",
    identity: "恒等式（解集 = 定义域）",
    cofinite: "定义域内除去若干点",
  };

  function answerText(ans) {
    if (!ans) return "";
    if (ans.type === "empty") return "无解（空集）";
    if (ans.type === "identity") return "恒等式（解集 = 定义域）";
    if (ans.type === "cofinite") return "定义域内除去 x = " + ans.values.join("、");
    return "x = " + ans.values.join("、");
  }

  function nodeHtml(n) {
    let h = `<div class="node ${n.step_status}">`;
    if (n.cond_text) h += `<div><span class="badge">分支：${esc(n.cond_text)}</span></div>`;
    h += `<div class="eqline">${n.eq_html}</div>`;
    h += `<div class="meta">当前定义域：${esc(n.domain_text)}`;
    if (n.conds_text.length) h += `；本支条件：${esc(n.conds_text.join("，"))}`;
    h += `</div>`;
    if (n.step_message)
      h += `<div class="status ${n.step_status}">${STATUS_ICON[n.step_status] || ""} ${esc(n.step_message)}</div>`;

    // 末支答案
    if (n.is_leaf) {
      h += `<div class="answer-box">`;
      if (n.leaf_answer) {
        const st = n.leaf_status || "";
        h += `<div>本支解集答案：<b>${esc(answerText(n.leaf_answer))}</b></div>`;
        if (n.leaf_message)
          h += `<div class="status ${st === "correct" ? "valid" : st}">${st === "correct" ? "✔" : st === "stale" ? "⟳" : "✘"} ${esc(n.leaf_message)}</div>`;
      } else {
        h += `<div class="muted">尚未填写本支解集</div>`;
      }
      if (!RO) {
        const cur = n.leaf_answer || { type: "finite", values: [] };
        h += `<form class="ans-form" data-nid="${n.id}" style="margin-top:6px">
          <select name="type">
            ${["finite", "empty", "identity", "cofinite"]
              .map((t) => `<option value="${t}" ${cur.type === t ? "selected" : ""}>${ANS_TYPE_LABEL[t]}</option>`)
              .join("")}
          </select>
          <input type="text" name="values" placeholder="如 1, -3/2（多个解用逗号分隔）"
                 value="${esc((cur.values || []).join(", "))}" style="min-width:240px">
          <button type="submit" class="small">提交本支答案</button>
        </form>`;
      }
      h += `</div>`;
    }

    // 操作按钮
    if (!RO) {
      h += `<div class="actions">`;
      if (n.is_leaf) {
        h += `<button class="small ghost" data-action="toggle" data-target="rw-${n.id}">改写这一步</button>`;
        h += `<button class="small ghost" data-action="toggle" data-target="sp-${n.id}">按 x = a 分类讨论</button>`;
      }
      if (n.kind === "rewrite") {
        h += `<button class="small ghost" data-action="toggle" data-target="ed-${n.id}">编辑本步</button>`;
        h += `<button class="small danger" data-action="del" data-nid="${n.id}">删除本步及后续</button>`;
      }
      if (n.children.length === 2) {
        h += `<button class="small ghost" data-action="toggle" data-target="es-${n.id}">修改分界值</button>`;
        h += `<button class="small danger" data-action="delkids" data-nid="${n.id}">撤销分类讨论</button>`;
      }
      if (n.children.length === 1) {
        h += `<button class="small danger" data-action="delkids" data-nid="${n.id}">删除后续步骤</button>`;
      }
      if (n.step_status === "stale") {
        h += `<button class="small" data-action="revalidate" data-nid="${n.id}">重判本步</button>`;
      }
      if (n.is_leaf && n.leaf_status === "stale") {
        h += `<button class="small" data-action="revalidate" data-nid="${n.id}">重判答案</button>`;
      }
      h += `</div>`;

      // 内联表单
      h += `<div class="inline-form" id="rw-${n.id}">
        <form class="rw-form" data-nid="${n.id}">
          新方程：
          <input type="text" name="p" placeholder="分子 P，如 (x-1)(x-2)" required> /
          <input type="text" name="q" placeholder="分母 Q，如 (x-2)(x+3)" required> = 0
          <button type="submit" class="small">判定这一步</button>
        </form></div>`;
      h += `<div class="inline-form" id="sp-${n.id}">
        <form class="sp-form" data-nid="${n.id}">
          按有理数 a 分类（一支 x = a，另一支 x ≠ a）：a =
          <input type="text" name="value" placeholder="如 2 或 -3/2" required>
          <button type="submit" class="small">分成两支</button>
        </form></div>`;
      h += `<div class="inline-form" id="ed-${n.id}">
        <form class="ed-form" data-nid="${n.id}">
          修改本步等式（下游旧判定将失效）：
          <input type="text" name="p" value="${esc(n.p_text)}" required> /
          <input type="text" name="q" value="${esc(n.q_text)}" required> = 0
          <button type="submit" class="small">保存并重判</button>
        </form></div>`;
      h += `<div class="inline-form" id="es-${n.id}">
        <form class="es-form" data-nid="${n.id}">
          新的分界值 a（两分支子树内的旧判定将失效）：
          <input type="text" name="value" value="${esc(n.split_value || "")}" required>
          <button type="submit" class="small">保存</button>
        </form></div>`;
    }

    if (n.children.length) {
      h += `<div class="kids">${n.children.map(nodeHtml).join("")}</div>`;
    }
    return h + `</div>`;
  }

  function render() {
    const t = TREE;
    const p = t.progress;
    const submitted = !!t.attempt.submitted;
    let h = "";
    if (submitted) {
      h += `<div class="banner done"><b>已交卷</b> · 原题解集汇总：<b>${esc(t.attempt.final_text)}</b>
        <div class="muted">交卷时间：${esc(t.attempt.submitted_at || "")}</div></div>`;
    } else {
      h += `<div class="banner">
        <div><b>${esc(t.problem.title)}</b>（${esc(t.attempt.student)}）</div>
        <div class="eqline">${t.problem.eq_html}</div>
        <div class="meta">原题定义域：${esc(t.problem.domain_text)}</div>
        <div class="progress">变形步骤 ${p.steps_valid}/${p.steps_total} 正确
          ${p.steps_bad ? `（${p.steps_bad} 个未通过/已失效）` : ""}
          · 末支答案 ${p.leaves_correct}/${p.leaves_total} 正确
          ${p.leaves_bad ? `（${p.leaves_bad} 个未通过/未填/已失效）` : ""}</div>
        ${RO ? "" : `
        <div style="margin-top:8px">
          <button id="submit-btn" ${p.can_submit ? "" : "disabled"}>交卷并汇总解集</button>
          <button id="reval-all-btn" class="ghost">重判所有失效步骤</button>
        </div>`}
      </div>`;
    }
    if (flash) {
      h += `<div class="banner ${flash.good ? "done" : ""}" style="${flash.good ? "" : "background:#fdeaea;border-color:#f0b4b4"}">${esc(flash.text)}</div>`;
    }
    h += `<div id="tree">${nodeHtml(t.root)}</div>`;
    app.innerHTML = h;

    if (!submitted && !RO) {
      document.getElementById("submit-btn").addEventListener("click", onSubmit);
      document.getElementById("reval-all-btn").addEventListener("click", onRevalidateAll);
    }
  }

  async function run(promise, okGood) {
    const data = await promise;
    if (data.error) {
      flash = { text: data.error, good: false };
    } else {
      flash = data.message ? { text: data.message, good: !!okGood } : null;
      if (data.valid === false || data.correct === false)
        flash = { text: data.message, good: false };
    }
    await refresh();
    if (flash) {
      const el = document.querySelector(".container .banner:nth-child(2)");
      if (el) el.scrollIntoView({ block: "nearest" });
    }
  }

  async function onSubmit() {
    const data = await post(`/api/attempts/${AID}/submit`, {});
    if (data.error) {
      flash = { text: data.error, good: false };
    } else {
      flash = {
        text: `交卷成功！原题解集：${data.final_text}` + (data.consistent ? "" : "（警告：与原题直接求解不一致，请联系老师）"),
        good: true,
      };
    }
    await refresh();
  }

  async function onRevalidateAll() {
    const data = await post(`/api/attempts/${AID}/revalidate_all`, {});
    flash = data.error
      ? { text: data.error, good: false }
      : { text: `已就地重判 ${data.revalidated} 处${data.skipped ? `，${data.skipped} 处因上游未通过被跳过` : ""}`, good: true };
    await refresh();
  }

  // 事件委托：按钮
  app.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-action]");
    if (!btn) return;
    const act = btn.dataset.action;
    const nid = Number(btn.dataset.nid);
    if (act === "toggle") {
      document.getElementById(btn.dataset.target).classList.toggle("open");
      return;
    }
    if (act === "del") {
      if (!confirm("确定删除本步及其全部后续演算？")) return;
      await run(post(`/api/nodes/${nid}/delete`, { attempt_id: AID }));
    } else if (act === "delkids") {
      if (!confirm("确定删除该步骤的全部后续（含分支）？")) return;
      await run(post(`/api/nodes/${nid}/delete_children`, { attempt_id: AID }));
    } else if (act === "revalidate") {
      await run(post(`/api/nodes/${nid}/revalidate`, { attempt_id: AID }), true);
    }
  });

  // 事件委托：表单
  app.addEventListener("submit", async (e) => {
    const f = e.target;
    const nid = Number(f.dataset.nid);
    e.preventDefault();
    if (f.classList.contains("rw-form")) {
      await run(post(`/api/nodes/${nid}/rewrite`, {
        attempt_id: AID, p: f.p.value, q: f.q.value,
      }), true);
    } else if (f.classList.contains("sp-form")) {
      await run(post(`/api/nodes/${nid}/split`, {
        attempt_id: AID, value: f.value.value,
      }), true);
    } else if (f.classList.contains("ed-form")) {
      if (!confirm("修改本步等式后，下游受影响的旧判定将失效。继续？")) return;
      await run(post(`/api/nodes/${nid}/edit`, {
        attempt_id: AID, p: f.p.value, q: f.q.value,
      }), true);
    } else if (f.classList.contains("es-form")) {
      if (!confirm("修改分界值后，两个分支子树内的旧判定将失效。继续？")) return;
      await run(post(`/api/nodes/${nid}/edit_split`, {
        attempt_id: AID, value: f.value.value,
      }), true);
    } else if (f.classList.contains("ans-form")) {
      await run(post(`/api/nodes/${nid}/answer`, {
        attempt_id: AID, type: f.type.value, values: f.values.value,
      }), true);
    }
  });

  refresh().catch((e) => {
    app.innerHTML = `<p class="msg bad">加载失败：${esc(e.message || e)}</p>`;
  });
})();
