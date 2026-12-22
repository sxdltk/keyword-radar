/* 调查前确认关键词：低置信的词标出来，改完再开始调查 */
function openKwConfirm(items) {
  return new Promise((resolve) => {
    const old = document.querySelector(".modal");
    if (old) old.remove();
    const state = {};
    (items || []).forEach((it) => {
      state[it.index] = (it.keywords || []).map((k) => ({
        word: k.word, low: !!k.low, role: k.role || "",
      }));
    });
    const modal = document.createElement("div");
    modal.className = "modal";
    const box = document.createElement("div");
    box.className = "modal-box";

    function roleTag(k) {
      if (k.role === "work" || k.role === "subject") {
        return '<span class="tag-sub">主体</span>';
      }
      if (k.role === "intent") {
        return '<span class="tag-int">意图</span>';
      }
      return "";
    }

    function chipRow(idx) {
      const ws = state[idx] || [];
      if (!ws.length) return '<span class="muted">没识别出关键词，可以在下面手动补</span>';
      return ws.map((k, i) =>
        '<span class="chip' + (k.low ? " low" : "") + '" title="' +
        (k.low ? "识别把握不大，多半是认错字，建议核对" : "") + '">' + esc(k.word) +
        roleTag(k) +
        '<span class="x" data-i="' + i + '">✕</span></span>').join("");
    }

    function bindChips() {
      box.querySelectorAll("[data-ci] .chip .x").forEach((x) => x.addEventListener("click", (e) => {
        e.stopPropagation();
        const wrap = x.closest("[data-ci]");
        const idx = Number(wrap.dataset.ci);
        state[idx].splice(Number(x.dataset.i), 1);
        wrap.innerHTML = chipRow(idx);
        bindChips();
      }));
    }

    let html = '<div class="acc-head" style="cursor:default"><span class="acc-caret">◈</span>' +
      '<span class="acc-title">确认关键词</span></div>';
    html += '<div class="muted">黄色的是识别把握不大、多半认错字的词；'
      + '<b>主体</b>是用户真正要找的东西（片名 / 产品名 / 专名），'
      + '<b>意图</b>只是"想干什么"（安装 / 在线观看这类），不会拿去单独搜索。'
      + '改掉或删掉再调查；没问题就直接确认。</div>';
    (items || []).forEach((it) => {
      html += '<div class="confirm-item"><div class="confirm-n">' + esc(it.name) + "</div>" +
        '<div class="chips" data-ci="' + it.index + '">' + chipRow(it.index) + "</div>" +
        '<div class="add-row"><input data-add="' + it.index + '" placeholder="补一个关键词，回车添加"></div></div>';
    });
    html += '<div class="actions"><button class="btn primary" id="kwcOk">确认并开始调查</button>' +
      '<button class="btn ghost" id="kwcSkip">跳过，直接调查</button><span class="hint" id="kwcHint"></span></div>';
    box.innerHTML = html;
    modal.appendChild(box);
    document.body.appendChild(modal);
    const close = (val) => { modal.remove(); resolve(val); };
    bindChips();
    box.querySelectorAll("[data-add]").forEach((inp) => inp.addEventListener("keydown", (e) => {
      if (e.key !== "Enter") return;
      e.preventDefault();
      const w = inp.value.trim();
      if (!w) return;
      const idx = Number(inp.dataset.add);
      if (!state[idx]) state[idx] = [];
      if (!state[idx].some((k) => k.word === w)) state[idx].push({ word: w, low: false });
      inp.value = "";
      const wrap = box.querySelector('[data-ci="' + idx + '"]');
      if (wrap) { wrap.innerHTML = chipRow(idx); bindChips(); }
    }));
    $("#kwcOk").addEventListener("click", () => {
      const confirm = {};
      Object.keys(state).forEach((k) => {
        const ws = state[k].map((x) => x.word).filter(Boolean);
        if (ws.length) confirm[k] = ws;
      });
      close(Object.keys(confirm).length ? confirm : null);
    });
    $("#kwcSkip").addEventListener("click", () => close(null));
    modal.addEventListener("click", (e) => { if (e.target === modal) close(null); });
  });
}
