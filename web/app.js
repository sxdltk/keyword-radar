"use strict";

/* ===================== 共享工具 ===================== */
const S = { keywords: [], intents: [], sources: new Set(), sourceDefs: [], taskId: null,
  results: [], groups: {}, software: null, ocrText: "", inputText: "", mode: "image" };
const EV = { list: [], overview: null, filter: "all", current: null, typeFilter: "all", clueType: "text", image: null, images: [], acc: {}, hitsExpanded: false, evSources: new Set(), evSrcFilter: new Set(), evTextFilter: "", evTimeFilter: "all", kwEdit: false, kwDraft: [], groupTags: [], batchTitle: "", groupDraft: "", selDraft: "", suggestions: [] };

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

async function api(path, opts) {
  opts = opts || {};
  // 带会话 Cookie 的写操作要带自定义头（服务端校验，防跨站提交）
  opts.headers = Object.assign({ "X-KR-Client": "1" }, opts.headers || {});
  const res = await fetch(path, opts);
  let data = {};
  try { data = await res.json(); } catch (e) { data = {}; }
  if (res.status === 401 && data.need_login) {
    location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search + location.hash);
    throw new Error("请先登录");
  }
  if (!res.ok) throw new Error(friendlyError(data.error || ("HTTP " + res.status), res.status));
  return data;
}

/* 服务端的英文异常翻成中文提示；原始错误只留在服务端日志里 */
function friendlyError(msg, status) {
  const raw = String(msg || "");
  const low = raw.toLowerCase();
  const rules = [
    ["cannot schedule new futures after interpreter shutdown", "任务中断了，请点「重新调查」再试一次"],
    ["not all arguments converted during string formatting", "格式化出错了，请点「重新调查」再试一次"],
    ["connection reset", "网络连接被中断，请重试"],
    ["timed out", "请求超时了，请稍后重试"],
    ["timeout", "请求超时了，请稍后重试"],
    ["ssl", "证书校验失败，请检查网络代理设置"],
    ["name or service not known", "域名解析失败，请检查网络"],
    ["temporary failure in name resolution", "域名解析失败，请检查网络"],
    ["no space left", "磁盘空间不足，请清理后再试"],
    ["permission denied", "没有权限，请检查文件权限"]
  ];
  for (const r of rules) {
    if (low.indexOf(r[0]) >= 0) return r[1];
  }
  if (status === 401) return "请先登录";
  if (status === 403) return "没有权限执行这个操作";
  if (status === 404) return "找不到对应的内容";
  if (status === 429) return "操作太频繁，请稍后再试";
  if (status >= 500) return "服务器出错了，请稍后重试";
  return raw;
}

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}


/* 时间显示：默认相对时间（2 天前），悬停看准确时间 */
function relTime(ts) {
  const diff = Date.now() / 1000 - Number(ts || 0);
  if (!(diff > 0)) return "刚刚";
  if (diff < 60) return "刚刚";
  if (diff < 3600) return Math.floor(diff / 60) + " 分钟前";
  if (diff < 86400) return Math.floor(diff / 3600) + " 小时前";
  if (diff < 86400 * 30) return Math.floor(diff / 86400) + " 天前";
  if (diff < 86400 * 365) return Math.floor(diff / 86400 / 30) + " 个月前";
  return Math.floor(diff / 86400 / 365) + " 年前";
}

function fmtFull(ts) {
  const d = new Date(Number(ts || 0) * 1000);
  const p = (n) => String(n).padStart(2, "0");
  return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) +
    " " + p(d.getHours()) + ":" + p(d.getMinutes()) + ":" + p(d.getSeconds());
}

function timeCell(ts) {
  if (!ts) return '<span class="dim">—</span>';
  return '<span title="' + fmtFull(ts) + '">' + esc(relTime(ts)) + "</span>";
}
function toast(msg, ms) {
  const el = $("#toast");
  // 长文本换行显示，右上角可手动关掉
  el.innerHTML = "";
  const span = document.createElement("span");
  span.className = "toast-msg";
  span.textContent = msg;
  const btn = document.createElement("button");
  btn.className = "toast-x";
  btn.type = "button";
  btn.title = "关闭";
  btn.textContent = "✕";
  btn.addEventListener("click", () => el.classList.add("hidden"));
  el.appendChild(span);
  el.appendChild(btn);
  el.classList.remove("hidden");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.add("hidden"), ms || 3200);
}

const TYPE_LABEL = {
  deployment: "部署", tutorial: "教程", source_code: "源码", software: "软件下载",
  package: "软件包", model: "模型/数据集", video: "视频", discussion: "问答讨论",
  resource: "影视资源", docs: "文档", web: "网页", other: "其他"
};
/* 只有软件 / 代码类结果才给"安装命令"，别在无关结果上乱冒 */
const INSTALLABLE_TYPES = ["software", "package", "source_code", "deployment"];
const BADGE = {
  deployment: "deploy", tutorial: "tut", source_code: "code", package: "pkg",
  model: "model", video: "video", discussion: "disc", software: "pkg",
  resource: "res", docs: "tut", web: ""
};


/* 图片放大：点缩略图开大图，点空白或 Esc 关闭 */
function openLightbox(src, title) {
  const old = document.querySelector(".lightbox");
  if (old) old.remove();
  const lb = document.createElement("div");
  lb.className = "lightbox";
  const img = document.createElement("img");
  img.src = src;
  img.alt = title || "";
  const btn = document.createElement("button");
  btn.className = "lightbox-close";
  btn.textContent = "✕ 关闭";
  lb.appendChild(img);
  lb.appendChild(btn);
  const close = () => { lb.remove(); document.removeEventListener("keydown", onKey); };
  const onKey = (e) => { if (e.key === "Escape") close(); };
  lb.addEventListener("click", (e) => { if (e.target === lb || e.target === btn) close(); });
  document.addEventListener("keydown", onKey);
  document.body.appendChild(lb);
}
/* 结果卡片（搜集台与事件台共用） */
function hitCard(h, idx) {
  const meta = h.meta || {};
  const facts = [];
  if (meta.stars) facts.push("★ " + meta.stars);
  if (meta.pulls) facts.push("⤓ " + meta.pulls);
  if (meta.views) facts.push("▶ " + meta.views);
  if (meta.play) facts.push("播放 " + meta.play);
  if (meta.downloads) facts.push("月下载 " + meta.downloads);
  if (meta.version) facts.push("v" + meta.version);
  if (meta.language) facts.push(meta.language);
  if (meta.license) facts.push(meta.license);
  if (meta.accepted) facts.push("已解决");
  if (meta.points) facts.push("▲ " + meta.points);
  return '<div class="item" data-idx="' + idx + '">' +
    '<div class="top"><span class="badge ' + (BADGE[h.type] || "") + '">' + esc(h.source) + "</span>" +
    '<span class="badge">' + esc(h.type_label || TYPE_LABEL[h.type] || "") + "</span>" +
    '<span style="margin-left:auto">' + esc(facts.join(" · ")) + "</span></div>" +
    '<a class="title" href="' + esc(h.url) + '" target="_blank" rel="noopener">' + esc(h.title) + "</a>" +
    (h.snippet ? '<div class="snip">' + esc(h.snippet) + "</div>" : "") +
    (h.matched && h.matched.length ? '<div class="match">匹配：' + esc(h.matched.join("、")) + "</div>" : "") +
    (h.query ? '<div class="match via">检索词：' + esc(h.query) + "</div>" : "") +
    '<div class="foot">' +
    '<button class="mini" data-act="sum">读页面</button>' +
    '<button class="mini" data-act="fav">收藏</button>' +
    '<button class="mini" data-act="copy">复制链接</button>' +
    (INSTALLABLE_TYPES.indexOf(h.type) >= 0 && !EV.noInstall ? '<button class="mini" data-act="install">安装命令</button>' : "") +
    "</div></div>";
}

function bindHitCards(root, list, eventId) {
  root.querySelectorAll(".item").forEach((el) => {
    const h = list[Number(el.dataset.idx)];
    if (!h) return;
    el.querySelector('[data-act="sum"]').addEventListener("click", () => openSummary(h));
    el.querySelector('[data-act="fav"]').addEventListener("click", () => toggleFav(h, eventId));
    el.querySelector('[data-act="copy"]').addEventListener("click", () => {
      navigator.clipboard.writeText(h.url).then(() => toast("链接已复制")).catch(() => toast(h.url));
    });
    const instBtn = el.querySelector('[data-act="install"]');
    if (instBtn) instBtn.addEventListener("click", () => {
      const cmd = (h.meta && h.meta.install) || ("git clone " + h.url);
      navigator.clipboard.writeText(cmd).then(() => toast("已复制：" + cmd)).catch(() => toast(cmd));
    });
  });
}

/* 折叠区块：报告按栏目折叠，默认只开最需要的那几块 */
function accBlock(id, title, meta, body, openDefault) {
  const open = EV.acc[id] !== undefined ? !!EV.acc[id] : !!openDefault;
  return '<div class="acc' + (open ? " open" : "") + '" data-acc="' + esc(id) + '">' +
    '<button type="button" class="acc-head" data-acc-toggle="' + esc(id) + '">' +
    '<span class="acc-caret">' + (open ? "\u25be" : "\u25b8") + "</span>" +
    '<span class="acc-title">' + title + "</span>" +
    (meta ? '<span class="acc-meta">' + meta + "</span>" : "") +
    "</button>" +
    '<div class="acc-body">' + body + "</div>" +
    "</div>";
}

function accTools() {
  return '<div class="acc-tools"><button type="button" class="btn ghost small" data-acc-all="open">全部展开</button>' +
    '<button type="button" class="btn ghost small" data-acc-all="close">全部收起</button></div>';
}

/* 岗位 JD 专用报告块 */
function jobBlockHtml(job) {
  const p = job.parsed || {};
  const assess = job.assessment || [];
  const plan = job.plan || [];
  const prep = job.prep || {};
  const kv = [
    ["岗位名称", p.title || "JD 未写"],
    ["岗位类型", p.role || "通用职能"],
    ["经验要求", p.experience || "JD 未写"],
    ["学历要求", p.education || "JD 未写"],
    ["薪资", p.salary || "JD 未写"],
    ["工作时间", p.schedule || "JD 未写"],
    ["工作地点", p.address || "JD 未写"],
    ["投递邮箱", p.email || "JD 未写"],
    ["联系电话", p.phone || "JD 未写"]
  ];
  let h = '<div class="job-block">';
  h += '<div class="job-banner">这是一份<b>岗位 JD</b>，下面是评估：岗位怎么样 · 你要准备什么 · 你要学什么</div>';
  h += '<div class="job-kv">' + kv.map((k) =>
    '<div class="kv"><b>' + esc(k[0]) + "</b>" + esc(k[1]) + "</div>").join("") + "</div>";

  if (assess.length) {
    h += accBlock("job-assess", "这个岗位怎么样", assess.length + " 条",
      '<div class="job-assess">' + assess.map((a) =>
        '<div class="item"><b>' + esc(a.point) + "</b><span>" + esc(a.detail) + "</span></div>").join("") + "</div>", true);
  }

  const checks = [].concat(prep.materials || [], prep.experiences || [], prep.portfolio || []);
  if (checks.length) {
    h += accBlock("job-prep", "我要准备什么", checks.length + " 项",
      '<div class="job-check">' + checks.map((c) =>
        '<div class="row"><i class="box"></i><span>' + esc(c) + "</span></div>").join("") + "</div>", false);
  }
  if ((prep.checklist || []).length) {
    h += accBlock("job-check", "逐条自查（对照 JD 原文）", prep.checklist.length + " 条",
      '<table class="job-table"><thead><tr><th>来源</th><th>JD 原文</th><th>达标</th></tr></thead><tbody>' +
      prep.checklist.map((c) => "<tr><td>" + esc(c.tag) + "</td><td>" + esc(c.text) +
        '</td><td class="ck">\u2610</td></tr>').join("") + "</tbody></table>", false);
  }

  const levels = { must: "必学", plus: "加分", adv: "进阶" };
  ["must", "plus", "adv"].forEach((lv) => {
    const items = plan.filter((x) => (x.level || "must") === lv);
    if (!items.length) return;
    let body = "";
    items.forEach((it) => {
      body += '<div class="job-item">';
      body += '<div class="ji-head">' + esc(it.name) + '<span class="ji-cap">' + esc(it.capability || "") + "</span></div>";
      if (it.why) body += '<div class="ji-why">' + esc(it.why) + "</div>";
      if ((it.points || []).length) {
        body += '<ul class="ji-points">' + it.points.map((p) => "<li>" + esc(p) + "</li>").join("") + "</ul>";
      }
      if ((it.terms || []).length) {
        body += '<div class="ji-terms">' + it.terms.map((t) => '<span class="term">' + esc(t) + "</span>").join("") + "</div>";
      }
      body += "</div>";
    });
    h += accBlock("job-learn-" + lv, "我要学什么 · " + levels[lv], items.length + " 项", body, false);
  });

  h += "</div>";
  return h;
}

/* 命令说明：优先用后端生成的 note，老数据没有则前端按命令格式兜底解释 */
const CMD_EXPLAIN = [
  [/^npm install -g\s+(.+)$/, "全局安装 npm 包「$1」，装完命令行可以直接调用"],
  [/^npm (?:i|install|add)\s+(.+)$/, "把 npm 包「$1」装进当前项目（Node.js 生态）"],
  [/^pnpm add\s+(.+)$/, "用 pnpm 把「$1」加进当前项目"],
  [/^yarn add\s+(.+)$/, "用 yarn 把「$1」加进当前项目"],
  [/^uv pip install\s+(.+)$/, "用 uv（更快）安装 Python 包「$1」"],
  [/^pip3? install\s+(.+)$/, "用 pip 安装 Python 包「$1」"],
  [/^pipx install\s+(.+)$/, "用 pipx 把「$1」装成独立的命令行工具"],
  [/^cargo install\s+(.+)$/, "用 Cargo 编译安装 Rust 程序「$1」"],
  [/^go install\s+(.+)$/, "用 Go 安装命令行工具「$1」"],
  [/^brew install --cask\s+(.+)$/, "用 Homebrew 安装 macOS 图形应用「$1」"],
  [/^brew install\s+(.+)$/, "用 Homebrew 安装「$1」（macOS）"],
  [/^apt(?:-get)? install\s+(.+)$/, "用 apt 安装系统包「$1」（Debian/Ubuntu，需要 root）"],
  [/^(?:yum|dnf) install\s+(.+)$/, "用 yum/dnf 安装系统包「$1」（需要 root）"],
  [/^apk add\s+(.+)$/, "用 apk 安装「$1」（Alpine）"],
  [/^winget install\s+(.+)$/, "用 winget 安装「$1」（Windows）"],
  [/^choco install\s+(.+)$/, "用 Chocolatey 安装「$1」（Windows）"],
  [/^nvm install\s+(.+)$/, "用 nvm 装上 Node.js $1 并切换过去"],
  [/^uv python install\s+(.+)$/, "用 uv 安装 Python $1（自带多版本管理）"],
  [/^docker pull\s+(.+)$/, "从镜像仓库拉取镜像「$1」到本地，之后就能 docker run"],
  [/^docker push\s+(.+)$/, "把本地镜像「$1」推送到镜像仓库"],
  [/^docker compose up(.+)$/, "用 compose 把整套服务拉起来$1（依赖在同一网络里互相直连）"],
  [/^docker-compose up(.+)$/, "用 compose 把整套服务拉起来$1"],
  [/^docker run\s+(.+)$/, "启动一个容器跑「$1」"],
  [/^docker build\s+(.+)$/, "把代码构建成镜像$1"],
  [/^git clone\s+(.+)$/, "把源码仓库「$1」克隆到本地"],
  [/^git checkout\s+(.+)$/, "切换到分支或提交 $1"],
  [/^helm install\s+(.+)$/, "用 Helm 把 chart「$1」装进 K8s 集群"],
  [/^kubectl apply\s+(.+)$/, "把 K8s 清单 $1 应用到集群"],
  [/^terraform init/, "初始化 Terraform，下载对应云厂商的 provider 插件"],
  [/^curl .*\|\s*(?:ba)?sh/, "官方一键安装脚本（联网直接执行）"],
  [/^wget\s+(.+)$/, "下载「$1」"],
  [/^python3? -m venv\s+(.+)$/, "创建 Python 虚拟环境 $1，把依赖隔离开"],
  [/^source\s+(.+)$/, "激活虚拟环境 $1，之后的 python/pip 只影响这个环境"],
  [/^chmod\s+(?:\+x\s+)?(.+)$/, "给「$1」加上可执行权限"],
  [/^make$/, "执行 Makefile 的默认目标，编译项目"],
  [/^psql\b/, "连上 PostgreSQL 进命令行"],
  [/^mysql\b/, "连上 MySQL 进命令行"],
  [/^systemctl\s+(.+)$/, "systemctl $1（服务启停与状态）"],
  [/^export\s+(.+)$/, "设置环境变量 $1，让后面的命令找得到"],
];

function explainCmd(cmd, title) {
  const c = String(cmd || "").trim();
  for (const [re, tpl] of CMD_EXPLAIN) {
    const m = c.match(re);
    if (m) {
      let out = tpl.replace(/\$(\d)/g, (x, n) => (m[Number(n)] || "").trim());
      if (c.includes("| sh") || c.includes("| bash")) out += "。⚠️ 联网脚本直接执行，来源不明前先看一眼脚本内容";
      return out;
    }
  }
  return "获取并安装「" + String(title || c).slice(0, 40) + "」";
}

function softwareBlockHtml(sw, withTitle) {
  if (!sw || (!(sw.installs || []).length && !(sw.downloads || []).length)) return "";
  let html = '<div class="software-block">' + (withTitle === false ? "" : "<h3>获取软件 · 安装命令与下载地址</h3>");
  (sw.installs || []).forEach((i) => {
    const note = i.note || explainCmd(i.command, i.title);
    html += '<div class="cmd"><code>' + esc(i.command) + "</code>" +
      '<button class="mini" data-cmd="' + esc(i.command) + '">复制</button>' +
      (i.url ? '<a class="mini" href="' + esc(i.url) + '" target="_blank" rel="noopener">来源</a>' : "") +
      '</div><div class="cmd-note">' + esc(note) + "</div>";
  });
  if ((sw.downloads || []).length) {
    html += '<div class="dl">';
    (sw.downloads || []).forEach((d) => {
      html += '<div class="dl-item"><a href="' + esc(d.url) + '" target="_blank" rel="noopener">' + esc(d.repo) + " " + esc(d.tag || "") + "</a>" +
        (d.note ? '<div class="cmd-note">' + esc(d.note) + "</div>" : "") + "</div>";
    });
    html += "</div>";
  }
  return html + "</div>";
}

function bindSoftware(root) {
  root.querySelectorAll("[data-cmd]").forEach((b) => b.addEventListener("click", () => {
    navigator.clipboard.writeText(b.dataset.cmd).then(() => toast("已复制：" + b.dataset.cmd)).catch(() => toast(b.dataset.cmd));
  }));
}

/* ===================== 调查资料筛选（渠道 / 关键词 / 时间） ===================== */
const TIME_LABEL = { all: "全部时间", d1: "近一天", w1: "近一周", m1: "近一月", m3: "近三月", y1: "近一年" };
const TIME_SPAN = { all: 0, d1: 1, w1: 7, m1: 30, m3: 90, y1: 365 };

function parseHitTime(d) {
  if (!d) return 0;
  const s = String(d).trim();
  if (/^\d{13}$/.test(s)) return Number(s) / 1000;
  if (/^\d{10}$/.test(s)) return Number(s);
  const t = Date.parse(s);
  return isNaN(t) ? 0 : t / 1000;
}

function sourceLabel(id) {
  const d = (S.sourceDefs || []).find((s) => s.id === id);
  return d ? d.label : id;
}

function filterHits(hits) {
  const q = (EV.evTextFilter || "").trim().toLowerCase();
  const span = TIME_SPAN[EV.evTimeFilter] || 0;
  const now = Date.now() / 1000;
  return (hits || []).filter((h) => {
    if (EV.evSrcFilter.size && !EV.evSrcFilter.has(h.source || "")) return false;
    if (span) {
      const ts = parseHitTime(h.date);
      if (!ts || now - ts > span * 86400) return false;
    }
    if (q) {
      const hay = [h.title, h.url, h.snippet, h.author, (h.matched || []).join(" ")]
        .join(" ").toLowerCase();
      if (hay.indexOf(q) < 0) return false;
    }
    return true;
  });
}

function sourceFilterRow(hits) {
  const counts = {};
  (hits || []).forEach((h) => { const k = h.source || ""; counts[k] = (counts[k] || 0) + 1; });
  const keys = Object.keys(counts).sort((a, b) => counts[b] - counts[a]);
  return '<span class="fchip' + (EV.evSrcFilter.size ? "" : " active") + '" data-sf="">全部渠道 ' + (hits || []).length + "</span>" +
    keys.map((k) => '<span class="fchip' + (EV.evSrcFilter.has(k) ? " active" : "") + '" data-sf="' + esc(k) + '">' +
      esc(sourceLabel(k) || k) + " " + counts[k] + "</span>").join("");
}

function timeFilterHtml() {
  return Object.keys(TIME_LABEL).map((k) =>
    '<option value="' + k + '"' + (EV.evTimeFilter === k ? " selected" : "") + ">" + TIME_LABEL[k] + "</option>").join("");
}

/* 只刷新资料列表，保留筛选栏（免得输入时整块重绘丢焦点） */
function refreshHitsView() {
  const box = $("#evDetail");
  const ev = EV.current;
  if (!box || !ev) return;
  const hits = (ev.report || {}).hits || [];
  const base = filterHits(hits);
  const list = EV.typeFilter === "all" ? base : base.filter((h) => h.type === EV.typeFilter);
  const cap = EV.hitsExpanded ? list.length : 24;
  const shown = list.slice(0, cap);
  const resBox = box.querySelector("#evResults");
  if (resBox) {
    if (!list.length) {
      resBox.innerHTML = '<div class="empty">没有符合当前筛选的结果，换个渠道、类型或关键词再试试</div>';
    } else {
      resBox.innerHTML = shown.map((h, i) => hitCard(h, i)).join("");
      bindHitCards(resBox, list);
    }
  }
  const meta = box.querySelector('[data-acc="ev-hits"] .acc-meta');
  if (meta) meta.textContent = hits.length + " 条资料";
  const hint = box.querySelector("#evFilterHint");
  if (hint) hint.textContent = "当前筛选命中 " + list.length + " 条（共 " + hits.length + " 条资料）";
  const more = box.querySelector('[data-acc="ev-hits"] .more-row');
  if (list.length > cap) {
    if (more) more.remove();
    const row = document.createElement("div");
    row.className = "more-row";
    row.innerHTML = '<button type="button" class="btn ghost small" data-more-hits="1">展开全部 ' + list.length + " 条</button>";
    row.querySelector("button").addEventListener("click", () => {
      EV.hitsExpanded = true;
      renderEventDetail(EV.current);
    });
    if (resBox) resBox.parentNode.appendChild(row);
  } else if (more) {
    more.remove();
  }
}

function typeFilterRow(hits, groups, active) {
  const counts = {};
  hits.forEach((h) => { counts[h.type] = (counts[h.type] || 0) + 1; });
  const keys = Object.keys(counts);
  return '<span class="fchip' + (active === "all" ? " active" : "") + '" data-tf="all">全部 ' + hits.length + "</span>" +
    keys.map((k) => '<span class="fchip' + (active === k ? " active" : "") + '" data-tf="' + k + '">' +
      esc(TYPE_LABEL[k] || k) + " " + counts[k] + "</span>").join("");
}


/* 关键词编辑：增删改，改完可以只保存，也可以顺手重新调查 */
function renderKwBlock(ev, kws) {
  const words = (ev.keywords || []).map((k) => (k.word || k));
  if (!EV.kwEdit) {
    return '<div class="chips" style="margin-bottom:12px">' + (ev.keywords || []).map((k) =>
      '<span class="chip" title="' + esc((k.role === "user" ? "你指定的词" : "关键词匹配分（0-100，越高说明越贴近这条线索）")) + '">' + esc(k.word || k) + '<span class="w">' + Math.round((k.score || 0) * 100) + "</span></span>").join("") +
      '<button class="btn ghost small" data-kw-reid="1">重新识别</button>' +
      '<button class="btn ghost small" data-kw-edit="1">编辑关键词</button></div>';
  }
  const draft = EV.kwDraft && EV.kwDraft.length ? EV.kwDraft : words;
  return '<div class="kw-edit" id="kwEditBox">' +
    draft.map((w, i) => '<span class="chip">' + esc(w) + '<span class="x" data-kw-del="' + i + '">✕</span></span>').join("") +
    '<input id="kwNew" placeholder="输入新关键词，回车添加">' +
    '<button class="btn primary small" data-kw-save="1">保存</button>' +
    '<button class="btn ghost small" data-kw-save-rerun="1">保存并重新调查</button>' +
    '<button class="btn ghost small" data-kw-cancel="1">取消</button></div>';
}

async function saveKeywords(rerun) {
  const ev = EV.current;
  if (!ev) return;
  const draft = EV.kwDraft && EV.kwDraft.length ? EV.kwDraft : (ev.keywords || []).map((k) => (k.word || k));
  try {
    await api("/api/events/" + ev.id + "/keywords", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ keywords: draft, rerun: !!rerun }),
    });
    EV.kwEdit = false;
    EV.kwDraft = [];
    toast(rerun ? "关键词已保存，正在重新调查" : "关键词已保存");
    await loadEvents();
    await selectEvent(ev.id);
  } catch (err) { toast("保存失败：" + err.message); }
}
/* ===================== 顶部导航（带 hash 路由） ===================== */
/* 路由：#/events/:id · #/collect · #/history · #/favorites · #/settings
   刷新和后退都能回到原来那个页面/事件，不用改后端 */
const VIEW_HASH = { console: "#/events", main: "#/collect", history: "#/history",
  favorites: "#/favorites", settings: "#/settings" };

function parseRoute() {
  const h = String(location.hash || "").replace(/^#\/?/, "");
  const parts = h.split("/").filter(Boolean);
  if (!parts.length) return { view: "console", id: "" };
  const head = parts[0];
  if (head === "events") return { view: "console", id: parts[1] || "" };
  if (head === "collect") return { view: "main", id: "" };
  if (head === "history") return { view: "history", id: "" };
  if (head === "favorites") return { view: "favorites", id: "" };
  if (head === "settings") return { view: "settings", id: "" };
  return { view: "console", id: "" };
}

function showView(view, id) {
  $$(".tab").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  $$(".view").forEach((v) => v.classList.add("hidden"));
  const target = $("#view-" + view);
  if (target) target.classList.remove("hidden");
  // 切页面滚回顶部，别停在上一页的位置
  window.scrollTo({ top: 0, left: 0, behavior: "instant" });
  if (view === "console") {
    loadEvents();
    if (id && (!EV.current || EV.current.id !== id)) selectEvent(id);
  }
  if (view === "history") loadHistory(false);
  if (view === "favorites") loadFavorites();
  if (view === "settings") loadSettings();
}

function applyRoute() {
  const r = parseRoute();
  showView(r.view, r.id);
}

window.addEventListener("hashchange", applyRoute);

$$(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    const view = btn.dataset.view;
    const h = VIEW_HASH[view] || "#/events";
    // 窄屏点完就把菜单收起来
    const bar = document.querySelector(".topbar");
    if (bar) bar.classList.remove("nav-open");
    if (location.hash === h) { showView(view, ""); return; }
    location.hash = h;
  });
});

$("#navToggle").addEventListener("click", () => {
  const bar = document.querySelector(".topbar");
  if (bar) bar.classList.toggle("nav-open");
});

/* ===================== 通知：收件箱 + 浏览器弹窗 ===================== */
let lastNotifTs = 0;

function setBadge(n) {
  const el = $("#unreadBadge");
  if (!n) { el.classList.add("hidden"); return; }
  el.textContent = n > 99 ? "99+" : n;
  el.classList.remove("hidden");
}

function popup(n) {
  toast(n.title + " · " + (n.body || "").slice(0, 60), 5000);
  try {
    if (window.Notification && Notification.permission === "granted") {
      new Notification(n.title, { body: n.body || "", tag: "kr-" + n.id });
    }
  } catch (e) { /* 忽略 */ }
}

let notifPrimed = false;
async function pollNotifications() {
  try {
    const data = await api("/api/notifications?since=" + lastNotifTs);
    (data.items || []).forEach((n) => {
      if (n.created_at > lastNotifTs) lastNotifTs = Math.max(lastNotifTs, n.created_at);
      // 首次打开页面只更新角标，不把历史通知一条条弹出来
      if (!notifPrimed) return;
      popup(n);
    });
    notifPrimed = true;
    setBadge(data.unread || 0);
    if (EV.list.length) loadEvents(true);
  } catch (e) { /* 忽略 */ }
}

async function loadInbox() {
  const data = await api("/api/notifications");
  setBadge(data.unread || 0);
  const box = $("#inboxList");
  if (!(data.items || []).length) { box.innerHTML = '<div class="empty">暂无通知</div>'; return; }
  box.innerHTML = data.items.map((n) =>
    '<div class="inbox-item ' + (n.status === "unread" ? "unread" : "") + '" data-eid="' + esc(n.event_id || "") + '">' +
    '<div class="t">' + esc(n.title) + "</div>" +
    '<div class="b">' + esc((n.body || "").slice(0, 220)) + "</div>" +
    '<div class="d">' + timeCell(n.created_at) +
    (n.event_title ? " · " + esc(n.event_title) : "") + "</div></div>").join("");
  box.querySelectorAll(".inbox-item").forEach((el) => el.addEventListener("click", async () => {
    const eid = el.dataset.eid;
    if (!eid) return;
    $("#inboxDrawer").classList.add("hidden");
    location.hash = "#/events/" + eid;
  }));
}

$("#bellBtn").addEventListener("click", async () => {
  const drawer = $("#inboxDrawer");
  drawer.classList.toggle("hidden");
  if (!drawer.classList.contains("hidden")) {
    if (window.Notification && Notification.permission === "default") {
      try { await Notification.requestPermission(); } catch (e) {}
    }
    loadInbox();
  }
});
$("#closeDrawer").addEventListener("click", () => $("#inboxDrawer").classList.add("hidden"));
$("#markAllRead").addEventListener("click", async () => {
  await api("/api/notifications/read", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) });
  setBadge(0);
  loadInbox();
});

/* ===================== 事件台 ===================== */
$$(".sw[data-clue]").forEach((btn) => {
  btn.addEventListener("click", () => {
    $$(".sw[data-clue]").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    EV.clueType = btn.dataset.clue;
    ["text", "image", "url"].forEach((k) => $("#clue-" + k).classList.toggle("hidden", EV.clueType !== k));
  });
});

const evDrop = $("#eventDrop");
const evFile = $("#eventFile");
evDrop.addEventListener("click", () => evFile.click());
evFile.addEventListener("change", (e) => {
  const files = Array.from((e.target.files || []));
  if (files.length) addEventFiles(files);
  evFile.value = "";
});
["dragenter", "dragover"].forEach((ev) => evDrop.addEventListener(ev, (e) => { e.preventDefault(); evDrop.classList.add("over"); }));
["dragleave", "drop"].forEach((ev) => evDrop.addEventListener(ev, (e) => { e.preventDefault(); evDrop.classList.remove("over"); }));
evDrop.addEventListener("drop", (e) => {
  const files = Array.from((e.dataTransfer && e.dataTransfer.files) || []);
  if (files.length) { e.preventDefault(); addEventFiles(files); }
});
document.addEventListener("paste", (e) => {
  if ($("#view-console").classList.contains("hidden")) return;
  const items = (e.clipboardData || {}).items || [];
  for (const it of items) {
    if (it.type && it.type.indexOf("image") === 0) {
      const f = it.getAsFile();
      if (f) { e.preventDefault(); addEventFiles([f]); return; }
    }
  }
});

/* ============ 关键词预处理：历史关键词推荐 + 自己指定 ============ */
function tagChipHtml(w, kind, idx) {
  const cls = kind === "rec" ? "chip rec" : "chip user";
  const x = kind === "rec" ? "" : '<span class="x" data-tag-del="' + idx + '" data-w="' + esc(w) + '">✕</span>';
  return '<span class="' + cls + '" data-tag="' + kind + '" data-i="' + idx + '" data-w="' + esc(w) + '">' + esc(w) + x + "</span>";
}

function renderEventPrep() {
  const box = $("#eventPrep");
  if (!box) return;
  if (!EV.images.length) { box.classList.add("hidden"); box.innerHTML = ""; return; }
  box.classList.remove("hidden");
  const groupHtml = (EV.groupTags || []).map((w) =>
    '<span class="chip user">' + esc(w) + '<span class="x" data-gdel="' + esc(w) + '">✕</span></span>').join("");
  const suggHtml = (EV.suggestions || []).slice(0, 24).map((w) =>
    '<span class="chip sugg" data-sugg="' + esc(w) + '">' + esc(w) + "</span>").join("");
  box.innerHTML =
    '<div class="prep-head">' +
      '<label class="mini-field">本次标题<input id="evBatchTitle" value="' + esc(EV.batchTitle || "") + '" placeholder="自己起个标题（可选）"></label>' +
      '<label class="mini-field">整组关键词<input id="evGroupTags" value="' + esc(EV.groupDraft || "") + '" placeholder="例如：电影（回车加到所有图）"></label>' +
      '<label class="mini-field">加到勾选的图<input id="evSelTags" value="' + esc(EV.selDraft || "") + '" placeholder="例如：电影"></label>' +
      '<div class="prep-actions">' +
        '<button class="btn ghost small" id="evApplySelBtn">加到勾选的图</button>' +
        '<span class="hint" id="evPrepHint">点历史关键词可直接指定给勾选的图</span>' +
      "</div>" +
    "</div>" +
    (suggHtml ? '<div class="prep-sugg"><span class="prep-lbl">历史关键词</span>' + suggHtml + "</div>" : "") +
    '<div class="prep-group">' + (groupHtml ? '<span class="prep-lbl">整组指定</span>' + groupHtml : "") + "</div>" +
    '<div class="prep-list">' + EV.images.map((im, i) => {
      const own = im.tags || [];
      return '<div class="prep-item">' +
        '<label class="prep-pick"><input type="checkbox" data-sel="' + i + '"' + (im.sel !== false ? " checked" : "") + '><img src="' + im.url + '"></label>' +
        '<div class="prep-body">' +
          '<div class="prep-n">' + (i + 1) + ". " + esc(String(im.name).slice(0, 22)) + "</div>" +
          '<div class="prep-line"><span class="prep-lbl">指定</span>' +
            (own.length ? own.map((w) => tagChipHtml(w, "own", i)).join("") : '<span class="muted">还没指定</span>') +
            '<input class="prep-input" data-taginput="' + i + '" placeholder="输入关键词回车添加">' +
          "</div>" +
        "</div></div>";
    }).join("") + "</div>";
  bindEventPrep();
}

async function loadKeywordSuggestions() {
  try {
    const d = await api("/api/keywords/suggestions?limit=60");
    EV.suggestions = (d.suggestions || []).map((s) => s.word).filter(Boolean);
  } catch (err) {
    EV.suggestions = [];
  }
  renderEventPrep();
}

function applyWordsToImages(words, onlySelected) {
  const list = (words || []).filter(Boolean);
  if (!list.length) return 0;
  let n = 0;
  EV.images.forEach((im) => {
    if (onlySelected && im.sel === false) return;
    im.tags = im.tags || [];
    list.forEach((w) => {
      if (!im.tags.some((x) => x.toLowerCase() === String(w).toLowerCase())) { im.tags.push(w); n++; }
    });
  });
  return n;
}

function addImageTag(i, w) {
  const im = EV.images[i];
  if (!im || !w) return;
  im.tags = im.tags || [];
  if (!im.tags.some((x) => x.toLowerCase() === String(w).toLowerCase())) im.tags.push(w);
  renderEventPrep();
}

function removeImageTag(i, w) {
  const im = EV.images[i];
  if (!im) return;
  im.tags = (im.tags || []).filter((x) => x.toLowerCase() !== String(w).toLowerCase());
  renderEventPrep();
}

function applyTagsToSelected() {
  const raw = (($("#evSelTags") && $("#evSelTags").value) || "").trim();
  if (!raw) { toast("先在「加到勾选的图」里输入关键词"); return; }
  const words = raw.split(/[\s,，、;；]+/).filter(Boolean);
  const n = applyWordsToImages(words, true);
  EV.selDraft = "";
  if (!n) { toast("没有勾选的图"); return; }
  toast("已把 " + words.join("、") + " 指定给勾选的图");
  renderEventPrep();
}

function bindEventPrep() {
  const box = $("#eventPrep");
  if (!box) return;
  box.querySelectorAll("[data-sel]").forEach((el) => el.addEventListener("change", () => {
    const im = EV.images[Number(el.dataset.sel)];
    if (im) im.sel = el.checked;
  }));
  box.querySelectorAll("[data-sugg]").forEach((el) => el.addEventListener("click", () => {
    const w = el.dataset.sugg;
    const anySelected = EV.images.some((im) => im.sel !== false);
    const n = applyWordsToImages([w], anySelected);
    if (!n) { toast("没有勾选的图"); return; }
    toast("已把「" + w + "」指定给" + (anySelected ? "勾选的图" : "所有图"));
    renderEventPrep();
  }));
  box.querySelectorAll("[data-tag-del]").forEach((el) => el.addEventListener("click", (e) => {
    e.stopPropagation();
    removeImageTag(Number(el.dataset.tagDel), el.dataset.w);
  }));
  box.querySelectorAll("[data-taginput]").forEach((el) => el.addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const w = el.value.trim();
    if (!w) return;
    addImageTag(Number(el.dataset.taginput), w);
    el.value = "";
  }));
  const ap = $("#evApplySelBtn");
  if (ap) ap.addEventListener("click", applyTagsToSelected);
  const gi = $("#evGroupTags");
  if (gi) {
    gi.addEventListener("input", () => { EV.groupDraft = gi.value; });
    gi.addEventListener("keydown", (e) => {
      if (e.key !== "Enter") return;
      e.preventDefault();
      const w = gi.value.trim();
      if (!w) return;
      EV.groupTags = EV.groupTags || [];
      if (!EV.groupTags.includes(w)) EV.groupTags.push(w);
      EV.groupDraft = "";
      renderEventPrep();
    });
  }
  const si = $("#evSelTags");
  if (si) si.addEventListener("input", () => { EV.selDraft = si.value; });
  const bt = $("#evBatchTitle");
  if (bt) bt.addEventListener("input", () => { EV.batchTitle = bt.value; });
}

/* 多张截图：一次上传，平台自动按主题分组 */
function addEventFiles(files) {
  const list = Array.from(files || []).filter((f) => f && f.type && f.type.indexOf("image") === 0);
  if (!list.length) { toast("请提供图片文件"); return; }
  list.forEach((file) => {
    EV.images.push({ file: file, name: file.name || "截图", size: file.size || 0, url: URL.createObjectURL(file), rec: [], tags: [], sel: true, busy: false });
  });
  renderEventThumbs();
  toast("已加入 " + list.length + " 张截图");
}

function renderEventThumbs() {
  const box = $("#eventThumbs");
  if (!box) return;
  if (!EV.images.length) {
    box.classList.add("hidden");
    box.innerHTML = "";
    evDrop.classList.remove("hidden");
    return;
  }
  evDrop.classList.add("hidden");
  box.classList.remove("hidden");
  box.innerHTML = '<div class="thumbs-head"><span>已选 <b>' + EV.images.length +
    '</b> 张截图 · 平台会自动判定哪些是同一主题</span>' +
    '<button class="btn ghost small" id="eventClearImages">全部移除</button></div>' +
    '<div class="thumb-grid">' + EV.images.map((im, i) =>
      '<div class="thumb"><img src="' + im.url + '" alt="">' +
      '<button class="thumb-x" data-th="' + i + '" title="移除">\u00d7</button>' +
      '<div class="thumb-n">' + esc(String(im.name).slice(0, 16)) + "</div></div>").join("") + "</div>";
  box.querySelectorAll("[data-th]").forEach((b) => b.addEventListener("click", () => {
    const i = Number(b.dataset.th);
    const im = EV.images[i];
    if (im && im.url) { try { URL.revokeObjectURL(im.url); } catch (e) {} }
    EV.images.splice(i, 1);
    renderEventThumbs();
  }));
  const clr = $("#eventClearImages");
  if (clr) clr.addEventListener("click", () => {
    EV.images.forEach((im) => { try { URL.revokeObjectURL(im.url); } catch (e) {} });
    EV.images = [];
    EV.groupTags = [];
    renderEventThumbs();
  });
  renderEventPrep();
}

$("#createEventBtn").addEventListener("click", async () => {
  const btn = $("#createEventBtn");
  const hint = $("#createHint");
  btn.disabled = true; btn.textContent = "登记中…";
  try {
    const payload = {
      clue_type: EV.clueType,
      priority: $("#evPriority").value,
      custom: $("#evCustom").value || "",
      sources: Array.from(EV.evSources),   // 多选；空 = 全部渠道
    };
    let ev;
    let batch = null;
    if (EV.clueType === "image") {
      if (!EV.images.length) { toast("先选择截图"); return; }
      // 调查前先确认关键词：识别把握不大的词标出来，改完再开始调查
      let confirmMap = null;
      try {
        const fdPrev = new FormData();
        EV.images.forEach((im) => fdPrev.append("image", im.file, im.name));
        btn.textContent = "识别中…";
        const pv = await api("/api/events/preview", { method: "POST", body: fdPrev });
        btn.textContent = "登记中…";
        if ((pv.items || []).length) {
          const res = await openKwConfirm(pv.items);
          if (res) confirmMap = res;
        }
      } catch (err) {
        toast("识别失败：" + err.message, 4000);
        btn.textContent = "登记中…";
      }
      const fd = new FormData();
      EV.images.forEach((im) => fd.append("image", im.file, im.name));
      fd.append("clue_type", "image");
      fd.append("priority", payload.priority);
      fd.append("custom", payload.custom);
      fd.append("sources", JSON.stringify(payload.sources));
      // 用户指定的关键词：单图给这张，整组给全部
      const tagsMap = {};
      EV.images.forEach((im, i) => {
        if ((im.tags || []).length) tagsMap[String(i)] = im.tags;
      });
      const bt = (EV.batchTitle || "").trim();
      if (bt) fd.append("title", bt);
      if (EV.images.length > 1) {
        if (Object.keys(tagsMap).length) fd.append("tags", JSON.stringify(tagsMap));
        if ((EV.groupTags || []).length) fd.append("group_tags", JSON.stringify(EV.groupTags));
        if (confirmMap) fd.append("confirm", JSON.stringify(confirmMap));
        batch = await api("/api/events/batch", { method: "POST", body: fd });
        ev = (batch.events || [])[0];
      } else {
        const one = ((EV.images[0] && EV.images[0].tags) || []).slice();
        (EV.groupTags || []).forEach((w) => {
          if (!one.some((x) => x.toLowerCase() === String(w).toLowerCase())) one.push(w);
        });
        if (one.length) fd.append("tags", JSON.stringify(one));
        const cw = confirmMap && (confirmMap["0"] || confirmMap[0]);
        if (cw && cw.length) fd.append("confirm", JSON.stringify(cw));
        ev = await api("/api/events", { method: "POST", body: fd });
      }
      EV.batchTitle = "";
      EV.groupTags = [];
      EV.groupDraft = "";
      EV.selDraft = "";
    } else {
      payload.clue = EV.clueType === "url" ? ($("#clueUrl").value || "").trim() : ($("#clueText").value || "").trim();
      if (!payload.clue) { toast(EV.clueType === "url" ? "填一个链接" : "写点线索内容"); return; }
      if (EV.clueType === "text") {
        // 多行文字 = 多条线索，一次提交让平台自动分组
        const lines = payload.clue.split("\n").map((s) => s.trim()).filter(Boolean);
        if (lines.length === 1) {
          // 单条文字线索也先确认关键词：能改词、删词、把泛词改成主体词
          try {
            btn.textContent = "识别中…";
            const pv = await api("/api/events/preview-text", {
              method: "POST", headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ text: payload.clue }),
            });
            btn.textContent = "登记中…";
            if ((pv.items || []).length) {
              const res = await openKwConfirm(pv.items);
              if (res) {
                const cw = res["0"] || res[0];
                if (cw && cw.length) payload.confirm = cw;
              }
            }
          } catch (err) {
            btn.textContent = "登记中…";
          }
        }
        if (lines.length > 1) {
          const fd = new FormData();
          fd.append("text", lines.join("\n"));
          fd.append("priority", payload.priority);
          fd.append("custom", payload.custom);
          fd.append("sources", JSON.stringify(payload.sources));
          batch = await api("/api/events/batch", { method: "POST", body: fd });
          ev = (batch.events || [])[0];
        }
      }
      if (!ev) {
        ev = await api("/api/events", {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload)
        });
      }
    }
    if (batch) {
      const names = (batch.events || []).map((e) => e.title);
      const links = batch.links || [];
      // 一次拆出十几个主题时别把提示刷成一行账
      const shown = names.slice(0, 5);
      let msg = "已拆成 " + batch.groups + " 个事件：" + shown.join(" / ");
      if (names.length > shown.length) msg += " 等 " + names.length + " 个主题";
      if (links.length) {
        const ls = links.slice(0, 3).map((l) => l.a_title + " ↔ " + l.b_title);
        msg += "；互相关联：" + ls.join("，");
        if (links.length > ls.length) msg += " 等 " + links.length + " 组";
      }
      hint.textContent = msg + " · 平台正在后台调查";
      toast("自动分成 " + batch.groups + " 个事件，" + links.length + " 组关联", 4200);
      EV.images.forEach((im) => { try { URL.revokeObjectURL(im.url); } catch (e) {} });
      EV.images = [];
      renderEventThumbs();
    } else {
      hint.textContent = "已登记：" + ev.title + "，平台正在后台调查…";
      toast("事件已登记，平台开始自动调查");
    }
    $("#clueText").value = ""; $("#clueUrl").value = "";
    await loadEvents();
    await selectEvent(ev.id);
    loadKeywordSuggestions();
  } catch (err) {
    toast("登记失败：" + err.message, 4000);
  } finally {
    btn.disabled = false; btn.textContent = "登记并开始调查";
  }
});

async function loadEvents(quiet) {
  if (!quiet) {
    const box = $("#evList");
    if (box && !EV.list.length) box.innerHTML = '<div class="empty">加载中…</div>';
  }
  const data = await api("/api/events");
  EV.list = data.events || [];
  EV.overview = data.overview || null;
  EV.loaded = true;
  renderEventFilters();
  renderEventList();
  if (!quiet && EV.current) {
    const fresh = EV.list.find((e) => e.id === EV.current.id);
    if (fresh) { EV.current = Object.assign({}, EV.current, fresh); renderEventDetail(EV.current); }
  }
}

const EV_STATUS_FILTERS = {
  all: "全部", open: "待调查", investigating: "调查中",
  awaiting_action: "待我处理", resolved: "已处理", dismissed: "已忽略"
};

function renderEventFilters() {
  const ov = EV.overview || { buckets: {}, total: EV.list.length };
  const counts = Object.assign({ all: ov.total || 0 }, ov.buckets || {});
  $("#evFilters").innerHTML = Object.keys(EV_STATUS_FILTERS).map((k) =>
    '<span class="fchip' + (EV.filter === k ? " active" : "") + '" data-ef="' + k + '">' +
    EV_STATUS_FILTERS[k] + " " + (counts[k] || 0) + "</span>").join("");
  $$("#evFilters .fchip").forEach((el) => el.addEventListener("click", () => {
    EV.filter = el.dataset.ef;
    renderEventFilters();
    renderEventList();
  }));
}

function renderEventList() {
  const items = EV.list.filter((e) => EV.filter === "all" || e.status === EV.filter);
  const box = $("#evList");
  if (!items.length) {
    // 数据还没回来之前别急着说"没有事件"——那一下闪烁最让人以为出错了
    box.innerHTML = EV.loaded ? '<div class="empty">这个状态下还没有事件</div>'
      : '<div class="empty">加载中…</div>';
    return;
  }
  box.innerHTML = items.map((e) => {
    const kws = (e.keywords || []).map((k) => (k.word || k)).slice(0, 4).join("、");
    const unread = e.status === "awaiting_action" && !e.read_at;
    const rel = (e.related || []).length;
    return '<div class="ev-item' + (EV.current && EV.current.id === e.id ? " active" : "") + '" data-eid="' + esc(e.id) + '">' +
      (unread ? '<span class="unread"></span>' : "<span></span>") +
      '<div class="body"><div class="t">' + esc(e.title) + "</div>" +
      '<div class="m"><span class="st ' + esc(e.status) + '">' + esc(e.status_label || e.status) + "</span>" +
      (rel ? '<span class="rel-badge" title="关联事件">关联 ' + rel + "</span>" : "") +
      (e.batch ? '<span class="batch-badge" title="同一次批量上传">同批</span>' : "") +
      (e.priority !== "normal" ? '<span class="prio ' + esc(e.priority) + '">' + esc(e.priority) + "</span>" : "") +
      "<span>" + timeCell(e.created_at) + "</span>" +
      (e.hit_count ? "<span>" + e.hit_count + " 条资料</span>" : "") +
      (kws ? "<span>· " + esc(kws) + "</span>" : "") +
      "</div></div>" +
      '<button class="mini ev-del" data-del="' + esc(e.id) + '" title="删除这个事件">删</button></div>';
  }).join("");
  box.querySelectorAll(".ev-item").forEach((el) =>
    el.addEventListener("click", () => selectEvent(el.dataset.eid)));
  box.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async (e) => {
    e.stopPropagation();
    const ev = EV.list.find((x) => x.id === b.dataset.del);
    await deleteEvent(b.dataset.del, (ev && ev.title) || "这个事件");
  }));
}

/* 删除事件：删前确认，删完回列表 */
async function deleteEvent(id, title) {
  const ok = await confirmModal(
    "删除事件",
    "确定删除《" + esc(title) + "》吗？<br>事件和它的报告会一起删掉，历史里会留一条删除记录。",
    "删除"
  );
  if (!ok) return;
  try {
    await api("/api/events/" + id + "/delete", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
    });
    toast("已删除事件");
    EV.current = null;
    if (location.hash.indexOf("#/events/") === 0) location.hash = "#/events";
    await loadEvents();
    // 右侧面板里还留着刚删掉的那份报告：清掉，或切到下一个事件
    const box = $("#evDetail");
    const next = (EV.list || [])[0];
    if (next && next.id) {
      await selectEvent(next.id);
    } else if (box) {
      box.innerHTML = '<div class="empty">从左侧选一个事件，查看调查过程与报告</div>';
    }
  } catch (err) {
    toast("删除失败：" + err.message);
  }
}

/* 通用二次确认弹窗 */
function confirmModal(title, body, okText) {
  return new Promise((resolve) => {
    const old = document.querySelector(".modal");
    if (old) old.remove();
    const modal = document.createElement("div");
    modal.className = "modal";
    modal.innerHTML = '<div class="modal-box">' +
      '<div class="acc-head" style="cursor:default"><span class="acc-caret">◈</span>' +
      "<span class=\"acc-title\">" + esc(title) + "</span></div>" +
      '<div class="muted">' + body + "</div>" +
      '<div class="actions"><button class="btn primary" id="cfOk">' + esc(okText || "确定") + "</button>" +
      '<button class="btn ghost" id="cfNo">取消</button></div></div>';
    document.body.appendChild(modal);
    const close = (v) => { modal.remove(); resolve(v); };
    modal.querySelector("#cfOk").addEventListener("click", () => close(true));
    modal.querySelector("#cfNo").addEventListener("click", () => close(false));
    modal.addEventListener("click", (e) => { if (e.target === modal) close(false); });
  });
}

let evPoll = null;
async function selectEvent(id) {
  clearInterval(evPoll);
  const detailBox = $("#evDetail");
  if (detailBox) detailBox.innerHTML = '<div class="empty">加载中…</div>';
  const ev = await api("/api/events/" + id);
  EV.current = ev;
  EV.typeFilter = "all";
  EV.evSrcFilter.clear();
  EV.evTextFilter = "";
  EV.evTimeFilter = "all";
  EV.kwEdit = false;
  EV.kwDraft = [];
  EV.hitsExpanded = false;
  renderEventDetail(ev);
  renderEventList();
  // 地址栏跟着走：刷新/后退还能回到这个事件
  if (location.hash !== "#/events/" + ev.id) location.hash = "#/events/" + ev.id;
  // 单栏布局时详情在列表下方，直接滚过去，别让人自己拉到底
  const panel = $("#evDetail");
  if (panel && window.matchMedia("(max-width:1100px)").matches) {
    panel.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  await api("/api/events/" + id + "/read", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) }).catch(() => {});
  if (ev.status === "investigating") {
    evPoll = setInterval(async () => {
      try {
        const fresh = await api("/api/events/" + id);
        EV.current = fresh;
        renderEventDetail(fresh);
        if (fresh.status !== "investigating") {
          clearInterval(evPoll);
          loadEvents();
        }
      } catch (e) { clearInterval(evPoll); }
    }, 2000);
  }
}

function renderEventDetail(ev) {
  const box = $("#evDetail");
  // 银行 / 生活 / 影视 / 岗位类：连单条结果上的"安装命令"都不给
  let evIntents = ev.intents;
  if (typeof evIntents === "string") {
    try { evIntents = JSON.parse(evIntents); } catch (e) { evIntents = []; }
  }
  if (!Array.isArray(evIntents)) evIntents = [];
  EV.noInstall = evIntents.some(
    (i) => ["media", "resource", "bank", "job", "life"].indexOf(i) >= 0);
  const report = ev.report || {};
  const hits = report.hits || [];
  const groups = report.groups || {};
  const kws = ev.keywords || [];
  let html = "";
  html += '<div class="d-head"><h3>' + esc(ev.title) + "</h3>" +
    '<span class="st ' + esc(ev.status) + '">' + esc(ev.status_label || ev.status) + "</span>" +
    (ev.priority !== "normal" ? '<span class="prio ' + esc(ev.priority) + '">' + esc(ev.priority) + "</span>" : "") +
    "</div>";
  html += '<div class="d-sub"><span>登记于 ' + timeCell(ev.created_at) + "</span>" +
    "<span>· " + (kws.length) + " 个关键词</span>" +
    (ev.clue_type ? "<span>· 线索：" + esc(ev.clue_type) + "</span>" : "") +
    (ev.time_hint ? '<span>· 时间线索：' + esc(ev.time_hint) + "</span>" : "") +
    ((ev.images || []).length > 1 ? '<span>· ' + ev.images.length + " 张截图</span>" : "") +
    (ev.error ? '<span style="color:#f2717d">· ' + esc(ev.error) + "</span>" : "") + "</div>";

  if (ev.status === "investigating") {
    html += '<div class="progress" style="margin-bottom:12px"><div class="bar"><span style="width:' +
      (ev.progress || 5) + '%"></span></div><div class="stage">' + esc(ev.stage || "调查中") + " · " + (ev.progress || 0) + "%</div></div>";
  }

  const jobDataEarly = report.job || null;
  const shots = ev.images || [];
  if (shots.length > 1) {
    html += '<div class="shot-strip">' + shots.map((im, i) =>
      '<div class="shot" data-zoom="/api/events/' + esc(ev.id) + '/image/' + i + '" data-zoom-title="' + esc(im.title || ("截图 " + (i + 1))) + '">' +
      '<img src="/api/events/' + esc(ev.id) + '/image/' + i + '" alt="线索截图 ' + (i + 1) + '">' +
      '<span>' + esc(im.title || ("截图 " + (i + 1))) + "</span></div>").join("") + "</div>";
  } else if (ev.image_path) {
    html += '<div class="clue-box shot-detail' + (jobDataEarly ? " job-shot" : "") + '">' +
      '<img data-zoom="/api/events/' + esc(ev.id) + '/image" src="/api/events/' + esc(ev.id) + '/image" alt="线索截图">' +
      (ev.ocr_text ? '<div class="shot-ocr"><b>截图里识别到的文字</b><pre>' + esc(String(ev.ocr_text).slice(0, 1500)) + "</pre></div>" : "") +
      "</div>";
  }
  if (ev.clue) {
    html += '<div class="clue-box">' + esc(ev.clue).slice(0, 1200) + "</div>";
  }
  if (jobDataEarly) {
    const jp = jobDataEarly.parsed || {};
    html += '<div class="chips job-chips" style="margin-bottom:12px">' +
      '<span class="chip tag-job">岗位 JD</span>' +
      '<span class="chip">' + esc(jp.role || "通用职能") + "</span>" +
      (jp.experience ? '<span class="chip">经验 ' + esc(jp.experience) + "</span>" : "") +
      (jp.salary ? '<span class="chip">薪资 ' + esc(jp.salary) + "</span>" : "") +
      (jp.email ? '<span class="chip">投递 ' + esc(jp.email) + "</span>" : "") +
      "</div>";
  } else if (kws.length || EV.kwEdit) {
    html += renderKwBlock(ev, kws);
  }

  const relList = ev.related || [];
  if (relList.length) {
    html += '<div class="related-block"><div class="rb-head">相关主题（' + relList.length + "）· 点一下跳过去</div>" +
      relList.map((r) => '<div class="rb-item" data-rel="' + esc(r.id || "") + '">' +
        '<div class="rb-t">' + esc(r.title || r.id || "") + "</div>" +
        (r.reason ? '<div class="rb-r">' + esc(r.reason) + "</div>" : "") +
        ((r.tokens || []).length ? '<div class="rb-k">' + r.tokens.map((t) =>
          '<span class="rb-kw">' + esc(t) + "</span>").join("") + "</div>" : "") +
        "</div>").join("") + "</div>";
  }
  if (ev.summary) {
    html += '<div class="report-summary"><b>调查结论</b><br>' + esc(ev.summary) + "</div>";
  }
  html += accTools();

  const jobData = report.job || null;
  if (jobData) html += jobBlockHtml(jobData);

  const swData = report.software || {};
  if ((swData.installs || []).length || (swData.downloads || []).length) {
    html += accBlock("ev-software", "获取软件 · 安装命令与下载地址",
      (swData.installs || []).length + " 条命令", softwareBlockHtml(swData, false), false);
  }

  if (hits.length && jobData) {
    html += accBlock("job-refs", "平台查到的学习资料", hits.length + " 条",
      '<div class="job-refs">' +
      hits.slice(0, 12).map((h) => '<a href="' + esc(h.url) + '" target="_blank" rel="noopener">' + esc(h.title) + '</a><span class="rsrc">' + esc(h.source || "") + "</span>").join("") +
      "</div>", false);
  } else if (hits.length) {
    const base = filterHits(hits);
    const list = EV.typeFilter === "all" ? base : base.filter((h) => h.type === EV.typeFilter);
    const cap = EV.hitsExpanded ? list.length : 30;
    const shown = list.slice(0, cap);
    html += accBlock("ev-hits", "调查资料",
      hits.length + " 条资料" + (list.length > cap ? "（先显示最相关的 " + cap + " 条）" : ""),
      '<div class="filter-row" id="evSrcRow"><span class="filter-cap">按渠道</span>' + sourceFilterRow(hits) + "</div>" +
      '<div class="filter-row" id="evTypeRow"><span class="filter-cap">按类型</span>' + typeFilterRow(hits, groups, EV.typeFilter) + "</div>" +
      '<div class="filter-bar">' +
      '<input id="evTextFilter" placeholder="按标题 / 链接 / 关键词过滤资料" value="' + esc(EV.evTextFilter) + '">' +
      '<select id="evTimeFilter">' + timeFilterHtml() + "</select>" +
      '<button type="button" class="btn ghost small" id="evClearFilter">清除筛选</button>' +
      '<span class="hint" id="evFilterHint">当前筛选命中 ' + list.length + " 条（共 " + hits.length + " 条资料）</span></div>" +
      (list.length
        ? '<div class="results" id="evResults">' + shown.map((h, i) => hitCard(h, i)).join("") + "</div>" +
          (list.length > cap ? '<div class="more-row"><button type="button" class="btn ghost small" data-more-hits="1">展开全部 ' + list.length + ' 条</button></div>' : "")
        : '<div class="empty">没有符合当前筛选的结果，换个渠道、类型或关键词再试试</div>'),
      true);
  } else if (ev.status === "awaiting_action") {
    html += '<div class="empty">报告为空，可能是渠道暂时不可用</div>';
  }

  if ((ev.log || []).length) {
    html += accBlock("ev-log", "事件时间线", (ev.log || []).length + " 条",
      '<div class="timeline">' + (ev.log || []).map((l) =>
      '<div class="tl-item kind-' + esc(l.kind) + '"><time>' + timeCell(l.at) +
      "</time>" + esc(l.message) + "</div>").join("") + "</div>", false);
  }

  const canClose = ev.status === "awaiting_action";
  const canReopen = ev.status === "resolved" || ev.status === "dismissed";
  html += '<div class="actions-bar">';
  if (canClose) {
    html += '<input id="evNote" placeholder="处理结论 / 备注（结案记录）">' +
      '<button class="btn primary" data-ea="resolve">我已处理，正式结案</button>' +
      '<button class="btn ghost" data-ea="dismiss">忽略</button>';
  } else if (canReopen) {
    html += '<button class="btn ghost" data-ea="reopen">撤销结案，重新放回待处理</button>' +
      '<span class="hint">结案备注：' + esc(ev.resolution || "（无）") + "</span>";
  } else {
    html += '<span class="hint">平台正在调查，完成后会自动把报告推送到收件箱</span>';
  }
  html += '<button class="btn ghost" data-ea="rerun">重新调查</button>';
  html += '<a class="btn ghost" href="/api/events/' + esc(ev.id) + '/report.md" target="_blank">导出报告</a>';
  html += '<button class="btn ghost danger" data-del-ev="1">删除这个事件</button>';
  html += "</div>";

  box.innerHTML = html;

  // 折叠区块交互
  box.querySelectorAll("[data-acc-toggle]").forEach((btn) => btn.addEventListener("click", () => {
    const id = btn.dataset.accToggle;
    const el = btn.closest(".acc");
    if (!el) return;
    const open = !el.classList.contains("open");
    el.classList.toggle("open", open);
    const caret = btn.querySelector(".acc-caret");
    if (caret) caret.textContent = open ? "\u25be" : "\u25b8";
    EV.acc[id] = open;
  }));
  box.querySelectorAll("[data-acc-all]").forEach((btn) => btn.addEventListener("click", () => {
    const wantOpen = btn.dataset.accAll === "open";
    box.querySelectorAll(".acc").forEach((el) => {
      el.classList.toggle("open", wantOpen);
      const caret = el.querySelector(".acc-caret");
      if (caret) caret.textContent = wantOpen ? "\u25be" : "\u25b8";
      if (el.dataset.acc) EV.acc[el.dataset.acc] = wantOpen;
    });
  }));
  /* 图片点开放大 */
  box.querySelectorAll("[data-zoom]").forEach((el) => el.addEventListener("click", () => {
    openLightbox(el.dataset.zoom, el.dataset.zoomTitle || "");
  }));
  /* 关键词编辑 */
  const kwReidBtn = box.querySelector("[data-kw-reid]");
  if (kwReidBtn) kwReidBtn.addEventListener("click", async () => {
    try {
      const res = await api("/api/events/" + EV.current.id + "/reidentify", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
      });
      toast("已按主要内容重新识别");
      await loadEvents();
      await selectEvent(res.id || EV.current.id);
    } catch (err) { toast("重新识别失败：" + err.message); }
  });
  const kwEditBtn = box.querySelector("[data-kw-edit]");
  if (kwEditBtn) kwEditBtn.addEventListener("click", () => {
    EV.kwDraft = (EV.current.keywords || []).map((k) => (k.word || k));
    EV.kwEdit = true;
    renderEventDetail(EV.current);
  });
  box.querySelectorAll("[data-kw-del]").forEach((el) => el.addEventListener("click", () => {
    const i = Number(el.dataset.kwDel);
    const words = EV.kwDraft && EV.kwDraft.length ? EV.kwDraft : (EV.current.keywords || []).map((k) => (k.word || k));
    EV.kwDraft = words.filter((_, idx) => idx !== i);
    renderEventDetail(EV.current);
  }));
  const kwCancel = box.querySelector("[data-kw-cancel]");
  if (kwCancel) kwCancel.addEventListener("click", () => {
    EV.kwEdit = false;
    EV.kwDraft = [];
    renderEventDetail(EV.current);
  });
  const kwSave = box.querySelector("[data-kw-save]");
  if (kwSave) kwSave.addEventListener("click", () => saveKeywords(false));
  const kwSaveRun = box.querySelector("[data-kw-save-rerun]");
  if (kwSaveRun) kwSaveRun.addEventListener("click", () => saveKeywords(true));
  const kwNew = box.querySelector("#kwNew");
  if (kwNew) kwNew.addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const w = kwNew.value.trim();
    if (!w) return;
    const words = EV.kwDraft && EV.kwDraft.length ? EV.kwDraft : (EV.current.keywords || []).map((k) => (k.word || k));
    if (!words.some((x) => x.toLowerCase() === w.toLowerCase())) {
      EV.kwDraft = words.concat([w]);
    }
    renderEventDetail(EV.current);
    const box2 = $("#kwNew");
    if (box2) box2.focus();
  });
  const moreBtn = box.querySelector("[data-more-hits]");
  if (moreBtn) moreBtn.addEventListener("click", () => {
    EV.hitsExpanded = true;
    renderEventDetail(EV.current);
  });

  const swBox = box.querySelector(".software-block");
  if (swBox) bindSoftware(swBox);
  const resBox = box.querySelector("#evResults");
  const baseHits = filterHits(hits);
  const hitList = EV.typeFilter === "all" ? baseHits : baseHits.filter((h) => h.type === EV.typeFilter);
  if (resBox) bindHitCards(resBox, hitList, ev.id);
  /* 调查资料筛选：渠道多选 / 关键词 / 时间 */
  const srcRow = box.querySelector("#evSrcRow");
  if (srcRow) {
    srcRow.querySelectorAll(".fchip").forEach((el) => el.addEventListener("click", () => {
      const v = el.dataset.sf;
      if (!v) EV.evSrcFilter.clear();
      else if (EV.evSrcFilter.has(v)) EV.evSrcFilter.delete(v);
      else EV.evSrcFilter.add(v);
      srcRow.querySelectorAll(".fchip").forEach((x) => {
        const id = x.dataset.sf;
        x.classList.toggle("active", id ? EV.evSrcFilter.has(id) : EV.evSrcFilter.size === 0);
      });
      refreshHitsView();
    }));
  }
  const tfInput = box.querySelector("#evTextFilter");
  if (tfInput) {
    let timer = null;
    tfInput.addEventListener("input", () => {
      EV.evTextFilter = tfInput.value;
      clearTimeout(timer);
      timer = setTimeout(refreshHitsView, 180);
    });
  }
  const tfSel = box.querySelector("#evTimeFilter");
  if (tfSel) tfSel.addEventListener("change", () => { EV.evTimeFilter = tfSel.value; refreshHitsView(); });
  const clrBtn = box.querySelector("#evClearFilter");
  if (clrBtn) clrBtn.addEventListener("click", () => {
    EV.evSrcFilter.clear();
    EV.evTextFilter = "";
    EV.evTimeFilter = "all";
    EV.typeFilter = "all";
    renderEventDetail(EV.current);
  });
  const tfRow = box.querySelector("#evTypeRow");
  if (tfRow) {
    tfRow.querySelectorAll(".fchip").forEach((el) => el.addEventListener("click", () => {
      EV.typeFilter = el.dataset.tf;
      renderEventDetail(EV.current);
    }));
  }
  box.querySelectorAll("[data-del-ev]").forEach((el) => el.addEventListener("click", async () => {
    await deleteEvent(ev.id, ev.title || "这个事件");
  }));
  box.querySelectorAll("[data-rel]").forEach((el) => el.addEventListener("click", () => {
    const rid = el.dataset.rel;
    if (rid) selectEvent(rid);
  }));
  box.querySelectorAll("[data-ea]").forEach((btn) => btn.addEventListener("click", async () => {
    const act = btn.dataset.ea;
    const note = (box.querySelector("#evNote") || {}).value || "";
    try {
      await api("/api/events/" + ev.id + "/" + act, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ note })
      });
      toast(act === "resolve" ? "已结案" : act === "dismiss" ? "已忽略" : act === "rerun" ? "已重新调查" : "已重新打开");
      await loadEvents();
      await selectEvent(ev.id);
    } catch (err) {
      toast("操作失败：" + err.message);
    }
  }));
}

$("#refreshEvents").addEventListener("click", () => loadEvents());

/* 批量重新调查：改了识别规则 / 关键词之后，把待处理的事件按当前关键词重跑一遍 */
$("#rerunAllEvents").addEventListener("click", async () => {
  if (!confirm("把待处理的事件按当前关键词重新调查一遍？\n会重新检索，并把新查到的链接推送到通知通道。")) return;
  try {
    const res = await api("/api/events/rerun-all", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ only_pending: true }),
    });
    toast("已启动 " + (res.count || 0) + " 个事件的重新调查");
    setTimeout(() => loadEvents(), 1200);
  } catch (err) { toast("操作失败：" + err.message); }
});

/* ===================== 搜集台 ===================== */
$$(".sw[data-mode]").forEach((btn) => {
  btn.addEventListener("click", () => {
    $$(".sw[data-mode]").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    S.mode = btn.dataset.mode;
    $("#mode-image").classList.toggle("hidden", S.mode !== "image");
    $("#mode-text").classList.toggle("hidden", S.mode !== "text");
    const mu = $("#mode-url");
    if (mu) mu.classList.toggle("hidden", S.mode !== "url");
  });
});

const drop = $("#drop");
const fileInput = $("#fileInput");
drop.addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", (e) => { if (e.target.files && e.target.files[0]) handleFile(e.target.files[0]); });
["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => {
  const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
  if (f) handleFile(f);
});
document.addEventListener("paste", (e) => {
  if (!$("#view-main").classList.contains("hidden")) return;
  const items = (e.clipboardData || {}).items || [];
  for (const it of items) {
    if (it.type && it.type.indexOf("image") === 0) {
      const f = it.getAsFile();
      if (f) { e.preventDefault(); handleFile(f); return; }
    }
  }
});
$("#textInput").addEventListener("paste", (e) => {
  const items = (e.clipboardData || {}).items || [];
  for (const it of items) {
    if (it.type && it.type.indexOf("image") === 0) {
      const f = it.getAsFile();
      if (f) { e.preventDefault(); handleFile(f); return; }
    }
  }
});

function handleFile(file) {
  if (!file.type || file.type.indexOf("image") !== 0) { toast("请提供图片文件"); return; }
  const reader = new FileReader();
  reader.onload = (e) => {
    $("#previewImg").src = e.target.result;
    $("#previewName").textContent = file.name + " · " + Math.round(file.size / 1024) + " KB";
    $("#preview").classList.remove("hidden");
    drop.classList.add("hidden");
    S.imageData = file;
  };
  reader.readAsDataURL(file);
}
/* 搜集台：链接模式（读页面 → 提关键词） */
$("#readUrlBtn").addEventListener("click", async () => {
  const url = ($("#urlInput").value || "").trim();
  const hint = $("#urlHint");
  if (!url) { hint.textContent = "先填一个链接"; return; }
  hint.textContent = "读取中…";
  try {
    const data = await api("/api/summary?url=" + encodeURIComponent(url));
    S.urlText = data.text || "";
    S.urlTitle = data.title || "";
    hint.innerHTML = "已读取：" + esc(data.title || url) + "（" + (data.text_len || 0) + " 字）" +
      (data.blocked ? "<br>这个站点要登录：在「设置 → 站点 Cookie」贴上 Cookie 再读一次" : "");
  } catch (err) {
    hint.textContent = "读取失败：" + friendlyError(err.message);
  }
});

$("#clearImage").addEventListener("click", () => {
  S.imageData = null; fileInput.value = "";
  $("#preview").classList.add("hidden");
  drop.classList.remove("hidden");
});

$("#analyzeBtn").addEventListener("click", async () => {
  const btn = $("#analyzeBtn");
  btn.disabled = true; btn.textContent = "识别中…";
  try {
    if (S.mode === "image") {
      if (!S.imageData) { toast("先选择一张截图"); return; }
      const fd = new FormData();
      fd.append("image", S.imageData);
      fd.append("text", $("#textInput").value || "");
      applyAnalysis(await api("/api/analyze/image", { method: "POST", body: fd }));
    } else if (S.mode === "url") {
      const url = ($("#urlInput").value || "").trim();
      if (!url) { toast("先填一个链接"); return; }
      const data = await api("/api/summary?url=" + encodeURIComponent(url));
      const body = (data.text || "") + "\n" + (data.title || "");
      if (!body.trim()) { toast("这个页面没读到正文，换个链接试试"); return; }
      applyAnalysis(await api("/api/analyze/text", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: body })
      }));
    } else {
      const text = $("#textInput").value.trim();
      if (!text) { toast("先输入一段文字"); return; }
      applyAnalysis(await api("/api/analyze/text", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text })
      }));
    }
  } catch (err) {
    toast("识别失败：" + err.message, 4000);
  } finally {
    btn.disabled = false; btn.textContent = "识别关键词";
  }
});

function applyAnalysis(data) {
  S.keywords = (data.keywords || []).map((k) => Object.assign({}, k));
  S.intents = data.intents || [];
  S.ocrText = data.ocr_text || "";
  S.inputText = $("#textInput").value || "";
  renderChips(); renderIntents();
  const bits = ["引擎：" + (data.engine || "local")];
  if (data.confidence) bits.push("OCR 置信度 " + data.confidence);
  if (data.summary) bits.push(data.summary);
  $("#analyzeHint").textContent = bits.join(" · ");
  if ((data.warnings || []).length) toast(data.warnings.join(" / "), 4200);
  toast(S.keywords.length ? "识别到 " + S.keywords.length + " 个关键词" : "没有提取到关键词，试试手动添加");
}

function renderChips() {
  const box = $("#kwChips");
  $("#kwCount").textContent = S.keywords.length;
  if (!S.keywords.length) { box.innerHTML = '<div class="empty">识别结果会出现在这里，可删可增</div>'; return; }
  box.innerHTML = S.keywords.map((k, i) =>
    '<span class="chip' + (k.manual ? " manual" : "") + '" title="' + esc(k.manual ? "手动加的词" : "关键词匹配分（0-100，越高说明越贴近这条线索）") + '">' + esc(k.word) +
    '<span class="w">' + Math.round((k.score || 0) * 100) + '</span><span class="x" data-i="' + i + '">×</span></span>').join("");
  box.querySelectorAll(".x").forEach((x) => x.addEventListener("click", () => {
    S.keywords.splice(Number(x.dataset.i), 1);
    renderChips();
  }));
}

function addKeyword(word, manual) {
  word = (word || "").trim();
  if (!word) return;
  if (S.keywords.some((k) => k.word.toLowerCase() === word.toLowerCase())) { toast("已存在该关键词"); return; }
  S.keywords.push({ word: word, score: manual ? 0.85 : 0.7, type: "term", count: 0, manual: !!manual });
  renderChips();
}
$("#addKw").addEventListener("click", () => { addKeyword($("#kwInput").value, true); $("#kwInput").value = ""; });
$("#kwInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter") { e.preventDefault(); addKeyword($("#kwInput").value, true); $("#kwInput").value = ""; }
});

function renderIntents() {
  const names = { deployment: "部署", source: "源码", tutorial: "教程", troubleshoot: "排错",
    download: "下载", comparison: "选型", api: "API" };
  $("#intentRow").innerHTML = (S.intents || []).map((i) => '<span class="intent">' + esc(names[i] || i) + "</span>").join("");
}

async function loadSources() {
  const data = await api("/api/sources");
  S.sourceDefs = data.sources || [];
  if (!S.sources.size) S.sourceDefs.forEach((s) => S.sources.add(s.id));
  renderSources();
  // 登记表单里的搜集渠道：默认全选（= 全部渠道）
  if (!EV.evSources.size) S.sourceDefs.forEach((s) => EV.evSources.add(s.id));
  renderEvSources();
}

/* 登记表单：搜集渠道多选（空 = 全部渠道） */
function renderEvSources() {
  const box = $("#evSourcesList");
  if (!box) return;
  box.innerHTML = S.sourceDefs.map((s) =>
    '<label class="msel-item"><input type="checkbox" value="' + s.id + '"' +
    (EV.evSources.has(s.id) ? " checked" : "") + '><span class="nm">' + esc(s.label) + "</span>" +
    '<span class="cat">' + esc(SRC_CAT_NAMES[s.category] || s.category) + "</span></label>").join("");
  $$("#evSourcesList input").forEach((cb) => cb.addEventListener("change", () => {
    if (cb.checked) EV.evSources.add(cb.value); else EV.evSources.delete(cb.value);
    renderEvSourcesLabel();
  }));
  renderEvSourcesLabel();
}

function renderEvSourcesLabel() {
  const btn = $("#evSourcesBtn");
  if (!btn) return;
  const n = EV.evSources.size, total = S.sourceDefs.length;
  const label = n === 0 ? "全部渠道（没勾＝全部）"
    : n >= total ? "全部渠道（" + total + " 个）"
    : "已选 " + n + " / " + total + " 个渠道";
  const el = btn.querySelector(".msel-label");
  if (el) el.textContent = label;
  const cnt = $("#evSourcesCount");
  if (cnt) cnt.textContent = n + " / " + total;
}

/* 下拉展开/收起 + 全选全不选 */
(function bindEvSources() {
  const btn = $("#evSourcesBtn");
  if (!btn) return;
  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    const wrap = $("#evSources");
    const panel = $("#evSourcesPanel");
    if (!panel.classList.contains("hidden")) {
      panel.classList.add("hidden");
      wrap.classList.remove("open");
      return;
    }
    panel.classList.remove("hidden");
    wrap.classList.add("open");
    // 下方空间不够就往上弹，别挡住"登记并开始调查"
    panel.classList.remove("up");
    const r = btn.getBoundingClientRect();
    const need = panel.offsetHeight + 12;
    if (r.bottom + need > window.innerHeight - 8 && r.top > need) panel.classList.add("up");
  });
  $("#evSourcesAll").addEventListener("click", (e) => {
    e.stopPropagation();
    EV.evSources = new Set(S.sourceDefs.map((s) => s.id));
    renderEvSources();
  });
  $("#evSourcesNone").addEventListener("click", (e) => {
    e.stopPropagation();
    EV.evSources.clear();
    renderEvSources();
  });
  document.addEventListener("click", (e) => {
    const wrap = $("#evSources");
    if (wrap && !wrap.contains(e.target)) {
      $("#evSourcesPanel").classList.add("hidden");
      wrap.classList.remove("open");
    }
  });
})();

const SRC_CAT_NAMES = { code: "源码", package: "软件包", model: "模型", community: "中文社区", video: "视频", qa: "问答", web: "网页" };

function renderSources() {
  const cats = {};
  S.sourceDefs.forEach((s) => { (cats[s.category] = cats[s.category] || []).push(s); });
  const names = SRC_CAT_NAMES;
  $("#sourceList").innerHTML = Object.keys(cats).map((cat) =>
    '<div style="grid-column:1/-1;font-size:11px;color:#5f6a7e;margin-top:6px">' + esc(names[cat] || cat) + "</div>" +
    cats[cat].map((s) =>
      '<label class="src"><input type="checkbox" value="' + s.id + '"' + (S.sources.has(s.id) ? " checked" : "") +
      ">" + esc(s.label) + '<span class="cat">' + esc(names[cat] || cat) + "</span></label>").join("")).join("");
  $$("#sourceList input").forEach((cb) => cb.addEventListener("change", () => {
    if (cb.checked) S.sources.add(cb.value); else S.sources.delete(cb.value);
  }));
}
$("#toggleAll").addEventListener("click", () => {
  if (S.sources.size === S.sourceDefs.length) S.sources.clear();
  else S.sourceDefs.forEach((s) => S.sources.add(s.id));
  renderSources();
});

$("#collectBtn").addEventListener("click", async () => {
  if (!S.keywords.length) { toast("先识别或手动添加关键词"); return; }
  if (!S.sources.size) { toast("至少勾选一个搜集渠道"); return; }
  const btn = $("#collectBtn");
  btn.disabled = true; btn.textContent = "搜集中…";
  $("#progress").classList.remove("hidden");
  try {
    const data = await api("/api/collect", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        keywords: S.keywords, custom: $("#customInput").value || "",
        sources: Array.from(S.sources), intents: S.intents,
        input_text: S.inputText, ocr_text: S.ocrText, kind: S.mode
      })
    });
    S.taskId = data.task_id;
    poll(data.task_id);
  } catch (err) {
    toast("搜集失败：" + err.message, 4000);
    btn.disabled = false; btn.textContent = "开始搜集";
  }
});

async function poll(id) {
  const task = await api("/api/task/" + id);
  const pct = task.progress || 0;
  $("#progressBar").style.width = pct + "%";
  $("#progressStage").textContent = (task.stage || "") + " · " + pct + "%";
  if (task.status === "done") {
    $("#progressBar").style.width = "100%";
    $("#progressStage").textContent = "完成";
    renderResults(task);
    $("#collectBtn").disabled = false;
    $("#collectBtn").textContent = "开始搜集";
    return;
  }
  if (task.status === "error") {
    toast("检索失败：" + (task.error || "未知错误"), 5000);
    $("#collectBtn").disabled = false; $("#collectBtn").textContent = "开始搜集";
    return;
  }
  setTimeout(() => poll(id), 900);
}

function renderResults(task) {
  const result = task.result || {};
  // 搜集台没有事件意图，安装命令照常给
  EV.noInstall = false;
  S.results = result.hits || [];
  S.groups = result.groups || {};
  S.software = result.software || null;
  $("#resultsCard").classList.remove("hidden");
  $("#expMd").href = "/api/export/" + task.id + ".md";
  $("#expJson").href = "/api/export/" + task.id + ".json";
  $("#expHtml").href = "/api/export/" + task.id + ".html";
  const filterRow = $("#filterRow");
  filterRow.innerHTML = typeFilterRow(S.results, S.groups, "all");
  filterRow.querySelectorAll(".fchip").forEach((el) => el.addEventListener("click", () => {
    filterRow.querySelectorAll(".fchip").forEach((x) => x.classList.remove("active"));
    el.classList.add("active");
    const key = el.dataset.tf;
    const list = key === "all" ? S.results : (S.groups[key] || []);
    const box = $("#results");
    box.innerHTML = list.map((h, i) => hitCard(h, i)).join("");
    bindHitCards(box, list);
  }));
  const swBox = $("#softwareBlock");
  swBox.outerHTML = softwareBlockHtml(S.software) || '<div class="software-block hidden" id="softwareBlock"></div>';
  const newSw = $("#softwareBlock");
  if (newSw) bindSoftware(newSw);
  const box = $("#results");
  box.innerHTML = S.results.map((h, i) => hitCard(h, i)).join("");
  bindHitCards(box, S.results);
  $("#resultsCard").scrollIntoView({ behavior: "smooth", block: "start" });
}

/* 读页面摘要 / 收藏 */
function openModal(title, html) {
  $("#modalTitle").textContent = title;
  $("#modalBody").innerHTML = html;
  $("#modal").classList.remove("hidden");
}
$("#modalClose").addEventListener("click", () => $("#modal").classList.add("hidden"));
$("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") $("#modal").classList.add("hidden"); });

async function openSummary(r) {
  if (!r) return;
  openModal("页面摘要", '<div class="muted">正在抓取并总结…</div>');
  try {
    const data = await api("/api/summary?url=" + encodeURIComponent(r.url));
    let html = '<div style="font-size:15px;font-weight:600;margin-bottom:8px">' + esc(data.title || r.title) + "</div>";
    html += '<div class="muted">' + esc(data.url) + " · 引擎 " + esc(data.engine) + "</div>";
    if (data.blocked) {
      html += '<div style="margin:10px 0;color:#f2b155">' + esc(data.blocked) + "</div>";
      html += '<div class="muted" style="margin:6px 0">这个站点要登录或有人机校验时，可在「设置 → 站点 Cookie」里贴上你自己账号的 Cookie，之后再读一次就通了。</div>';
      html += '<div style="margin:8px 0"><a href="' + esc(data.url) + '" target="_blank" rel="noreferrer">用浏览器直接打开这个页面</a></div>';
    }
    if (data.error) html += '<div style="margin:10px 0;color:#e07a5f">' + esc(data.error) + "</div>";
    if (data.summary) html += '<div style="margin:10px 0">' + esc(data.summary) + "</div>";
    if ((data.bullets || []).length) {
      html += "<ul>" + data.bullets.map((b) => "<li>" + esc(b) + "</li>").join("") + "</ul>";
    }
    openModal("页面摘要 · " + (r.title || ""), html);
  } catch (err) {
    openModal("页面摘要 · " + (r.title || ""), '<div class="muted">抓取失败：' + esc(err.message) + "</div>");
  }
}

async function toggleFav(r, eventId) {
  try {
    // event_id：收藏记在事件名下，之后改关键词、重新调查都跟着这个事件
    const res = await api("/api/favorite", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: r.url, title: r.title, source: r.source, event_id: eventId || "" })
    });
    toast(res.favorited ? "已收藏" : "已取消收藏");
  } catch (err) { toast("操作失败：" + err.message); }
}

/* 从收藏/历史跳回事件台并选中某个事件 */
function gotoConsole(eid) {
  const h = eid ? "#/events/" + eid : "#/events";
  if (location.hash === h) { showView("console", eid || ""); return; }
  location.hash = h;
}
/* 历史 / 收藏 */
const HIST_KIND = {
  read: "读过页面", read_fail: "读取失败", report: "调查完成",
  closed: "已结案", deleted: "已删除", keywords: "改过关键词",
};

async function loadHistory(more) {
  const box = $("#historyList");
  if (!more) { EV.histPage = 1; EV.histEntries = []; }
  if (!EV.histEntries || !EV.histEntries.length) box.innerHTML = '<div class="empty">加载中…</div>';
  const q = (EV.histQ || "").trim();
  const data = await api("/api/history?page=" + (EV.histPage || 1) + "&size=40&q=" + encodeURIComponent(q));
  const entries = data.entries || [];
  EV.histEntries = (EV.histEntries || []).concat(entries);
  EV.histTotal = data.total || 0;
  const tasks = data.tasks || [];
  const ledger = data.events || [];
  let html = "";
  // 事件台账：所有事件（含已结案/已忽略），删了也会留档；搜索时一起过滤
  const lq = (EV.histQ || "").trim().toLowerCase();
  const ledgerShown = lq
    ? ledger.filter((e) => ((e.title || "") + " " + (e.detail || "")).toLowerCase().indexOf(lq) >= 0)
    : ledger;
  html += '<div class="card-head sub-head"><h2>事件台账</h2><span class="hint">' + ledgerShown.length +
    (lq ? " / " + ledger.length : "") + " 个事件</span></div>";
  html += ledgerShown.length ? ledgerShown.map((e) => {
      const st = (e.detail || "").split(" · ")[0];
      const times = "创建 " + timeCell(e.created_at) + " · 更新 " + timeCell(e.updated_at) +
        (e.viewed_at ? " · 查看 " + timeCell(e.viewed_at) : "");
      return '<div class="hist-row"><span class="hist-kind">' + esc(st || "事件") + "</span>" +
        '<div class="t" style="flex:1;min-width:0"><b>' + esc(e.title || "") + "</b>" +
        '<div class="hist-time">' + times + "</div></div>" +
        (e.event_id ? '<button class="mini" data-hv-event="' + esc(e.event_id) + '">打开</button>' : "") +
        "</div>";
    }).join("") : '<div class="empty">' + (lq ? "没有符合条件的事件，换个词再搜搜" : "还没有事件") + "</div>";
  // 活动记录：读过页面、改过关键词、结案、删除事件都记在这里
  const shown = EV.histEntries || [];
  const hq = (EV.histQ || "").trim();
  html += '<div class="card-head sub-head"><h2>活动记录</h2><span class="hint">已显示 ' +
    shown.length + " / " + (EV.histTotal || 0) + " 条</span></div>";
  html += shown.length ? shown.map((e) => {
      const label = HIST_KIND[e.kind] || e.kind || "记录";
      const gone = e.event_id && e.event_exists === false;
      const jump = e.event_id && !gone ? '<button class="mini" data-hv-event="' + esc(e.event_id) + '">打开事件</button>' : "";
      const dead = gone ? '<span class="mini dead">已删除</span>' : "";
      const link = e.url ? '<a class="mini" href="' + esc(e.url) + '" target="_blank" rel="noopener">打开页面</a>' : "";
      return '<div class="hist-row"><span class="hist-kind">' + esc(label) + "</span>" +
        '<div class="t" style="flex:1;min-width:0"><b>' + esc(e.title || "") + "</b>" +
        (e.detail ? '<div class="hist-detail">' + esc(e.detail) + "</div>" : "") +
        '<div class="hist-time">' + timeCell(e.at) + "</div></div>" +
        link + dead + jump + "</div>";
    }).join("") : '<div class="empty">' + (hq ? "没有符合条件的结果，换个词再搜搜" : "还没有活动记录") + "</div>";
  // 检索任务：搜集台跑过的每一次检索
  html += '<div class="card-head sub-head"><h2>检索任务</h2><span class="hint">' + tasks.length + " 条</span></div>";
  html += tasks.length ? tasks.map((t) => {
      const kws = (t.keywords || []).map((k) => (k.word || k)).slice(0, 6).join("、");
      return '<div class="hist"><span class="dot ' + esc(t.status) + '"></span>' +
        '<div class="t"><b>' + esc(t.title || t.id) + '</b><div class="hist-time">' + timeCell(t.created_at) + " · " + esc(kws) + "</div></div>" +
        '<button class="mini" data-open="' + esc(t.id) + '">打开</button>' +
        '<button class="mini" data-del="' + esc(t.id) + '">删除</button></div>';
    }).join("") : '<div class="empty">还没有检索任务（在「搜集台」跑一次检索就会出现在这里）</div>';
  box.innerHTML = html;
  const moreBtn = $("#histMore");
  if (moreBtn) {
    const left = (EV.histTotal || 0) - (EV.histEntries || []).length;
    moreBtn.classList.toggle("hidden", left <= 0);
    moreBtn.textContent = "加载更多（还有 " + left + " 条）";
  }
  const cnt = $("#histCount");
  if (cnt) cnt.textContent = (EV.histTotal || 0) + " 条活动记录" + (hq ? "（搜索：" + hq + "）" : "");
  box.querySelectorAll("[data-hv-event]").forEach((b) => b.addEventListener("click", () => {
    gotoConsole(b.dataset.hvEvent);
  }));
  box.querySelectorAll("[data-open]").forEach((b) => b.addEventListener("click", async () => {
    const task = await api("/api/task/" + b.dataset.open);
    $$(".tab").forEach((x) => x.classList.remove("active"));
    $('.tab[data-view="main"]').classList.add("active");
    $$(".view").forEach((v) => v.classList.add("hidden"));
    $("#view-main").classList.remove("hidden");
    S.keywords = task.keywords || [];
    renderChips();
    renderResults(task);
  }));
  box.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
    await api("/api/task/delete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: b.dataset.del }) });
    loadHistory();
  }));
}
$("#refreshHistory").addEventListener("click", () => loadHistory(false));
$("#histMore").addEventListener("click", () => { EV.histPage = (EV.histPage || 1) + 1; loadHistory(true); });
let histTimer = null;
$("#histSearch").addEventListener("input", (e) => {
  EV.histQ = e.target.value || "";
  clearTimeout(histTimer);
  histTimer = setTimeout(() => loadHistory(false), 300);
});

async function loadFavorites() {
  const data = await api("/api/favorites");
  const box = $("#favList");
  if (!(data.favorites || []).length) {
    box.innerHTML = '<div class="empty">还没有收藏。在资料卡片上点「收藏」，或读页面后自动收藏，就存在这里了。</div>' +
      '<div class="actions"><button class="btn ghost small" id="favGoEvents">去事件台找线索</button>' +
      '<button class="btn ghost small" id="favGoCollect">去搜集台检索</button></div>';
    const ge = $("#favGoEvents");
    if (ge) ge.addEventListener("click", () => { location.hash = "#/events"; });
    const gc = $("#favGoCollect");
    if (gc) gc.addEventListener("click", () => { location.hash = "#/collect"; });
    return;
  }
  box.innerHTML = data.favorites.map((f) =>
    '<div class="hist"><div class="t"><b>' + esc(f.title || f.url) + "</b><div>" + esc(f.source || "") + " · " + esc(f.url) + "</div>" +
    (f.event_title ? '<div style="font-size:11.5px;color:var(--muted)">属于事件：' + esc(f.event_title) + "</div>" : "") +
    "</div>" +
    (f.event_id && f.event_exists ? '<button class="mini" data-fav-event="' + esc(f.event_id) + '">打开事件</button>' :
     (f.event_id ? '<span class="hint">事件已删除</span>' : "")) +
    '<a class="mini" href="' + esc(f.url) + '" target="_blank" rel="noopener">打开</a>' +
    '<button class="mini" data-unfav="' + esc(f.url) + '">取消收藏</button></div>').join("");
  box.querySelectorAll("[data-fav-event]").forEach((b) => b.addEventListener("click", () => {
    gotoConsole(b.dataset.favEvent);
  }));
  box.querySelectorAll("[data-unfav]").forEach((b) => b.addEventListener("click", async () => {
    await api("/api/favorite", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url: b.dataset.unfav }) });
    loadFavorites();
  }));
}

/* 设置 */
async function loadSettings() {
  const s = await api("/api/settings");
  const llm = s.llm || {};
  $("#llmEnabled").checked = !!llm.enabled;
  $("#llmBase").value = llm.base_url || "";
  $("#llmKey").placeholder = llm.has_key ? "已配置，留空不修改" : "填入 API Key";
  $("#llmChat").value = llm.chat_model || "";
  $("#llmVision").value = llm.vision_model || "";
  $("#ocrLang").value = s.ocr_lang || "chi_sim+eng";
  $("#ghToken").placeholder = s.has_github_token ? "已配置，留空不修改" : "ghp_xxx";
  $("#perSource").value = s.per_source_limit || 8;
  $("#resultLimit").value = s.result_limit || 120;
  $("#maxKw").value = s.max_keywords || 12;
  const nt = await api("/api/settings/notify");
  const chans = nt.channels || ["inbox"];
  Array.from($("#ntChannels").options).forEach((o) => { o.selected = chans.indexOf(o.value) >= 0; });
  // 密钥类字段：接口永远不回显原文，这里也不回填，只用占位符说明状态
  $("#ntWebhook").value = "";
  $("#ntWebhook").placeholder = nt.has_webhook ? "已配置，留空不修改" : "https://open.feishu.cn/open-apis/bot/v2/hook/xxx";
  $("#ntTemplate").value = nt.webhook_template || "";
  const em = nt.email || {};
  $("#ntSmtpHost").value = em.host || "";
  $("#ntSmtpPort").value = em.port || "";
  $("#ntSmtpUser").value = em.user || "";
  $("#ntSmtpPass").placeholder = em.has_password ? "已配置，留空不修改" : "";
  $("#ntSmtpFrom").value = em.from || "";
  $("#ntSmtpTo").value = em.to || "";
  // 链接推送（地址是密钥，接口不回显原文，也不回填）
  $("#lwUrl").value = "";
  $("#lwUrl").placeholder = nt.has_link_webhook ? "已配置，留空不修改" : "https://webhook.example.com/simple/xxxx";
  $("#lwFormat").value = nt.link_webhook_format || "json";
  $("#lwMode").value = nt.link_webhook_mode || "best";
  $("#lwLimit").value = nt.link_webhook_limit || 5;
  const ck = s.site_cookies || {};
  $("#ckList").textContent = Object.keys(ck).length
    ? "已配置域名：" + Object.keys(ck).join("、")
    : "还没有配置站点 Cookie";
}

$("#saveNotify").addEventListener("click", async () => {
  const chans = Array.from($("#ntChannels").selectedOptions).map((o) => o.value);
  const em = {
    host: $("#ntSmtpHost").value.trim(), port: Number($("#ntSmtpPort").value) || 465,
    user: $("#ntSmtpUser").value.trim(), from: $("#ntSmtpFrom").value.trim(),
    to: $("#ntSmtpTo").value.trim(), use_ssl: 1,
  };
  const pass = $("#ntSmtpPass").value.trim();
  if (pass) em.password = pass;
  const patch = { channels: chans, webhook_template: $("#ntTemplate").value.trim(), email: em };
  // 留空 = 不修改已配置的地址；填了新值才覆盖
  const hook = $("#ntWebhook").value.trim();
  if (hook) patch.webhook_url = hook;
  try {
    await api("/api/settings/notify", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(patch) });
    $("#notifyHint").textContent = "已保存";
    setTimeout(() => ($("#notifyHint").textContent = ""), 2000);
    loadSettings();
  } catch (err) { toast("保存失败：" + err.message); }
});

$("#testNotify").addEventListener("click", async () => {
  const channel = ($("#ntChannels").value || "inbox");
  try {
    await api("/api/notify/test", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ channel }) });
    toast("测试消息已发送");
    loadInbox();
  } catch (err) { toast("发送失败：" + err.message, 4000); }
});

/* 链接推送 / 站点 Cookie */
$("#saveLinkWebhook").addEventListener("click", async () => {
  const patch = {
    link_webhook_format: $("#lwFormat").value,
    link_webhook_mode: $("#lwMode").value,
    link_webhook_limit: Number($("#lwLimit").value) || 5,
  };
  // 留空 = 不修改已配置的地址；填了新值才覆盖
  const lw = $("#lwUrl").value.trim();
  if (lw) patch.link_webhook_url = lw;
  try {
    await api("/api/settings/notify", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(patch) });
    $("#lwHint").textContent = "已保存";
    loadSettings();
  } catch (err) { $("#lwHint").textContent = "保存失败：" + err.message; }
});

$("#testLinkWebhook").addEventListener("click", async () => {
  try {
    const r = await api("/api/notify/test", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ channel: "link_webhook" }) });
    $("#lwHint").textContent = "已发送 " + (r.sent || 0) + " 条，去接收端看看";
  } catch (err) { $("#lwHint").textContent = "发送失败：" + err.message; }
});

$("#saveCookie").addEventListener("click", async () => {
  const dom = $("#ckDomain").value.trim().replace(/^https?:\/\//, "").replace(/\/.*$/, "");
  const val = $("#ckValue").value.trim();
  if (!dom || !val) { $("#ckHint").textContent = "域名和 Cookie 都要填"; return; }
  try {
    const cur = (await api("/api/settings")).site_cookies || {};
    const patch = {};
    Object.keys(cur).forEach((k) => { patch[k] = "__keep__"; });
    patch[dom] = val;
    await api("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ site_cookies: patch }) });
    $("#ckValue").value = "";
    $("#ckHint").textContent = "已保存";
    loadSettings();
  } catch (err) { $("#ckHint").textContent = "保存失败：" + err.message; }
});

$("#clearCookie").addEventListener("click", async () => {
  const dom = $("#ckDomain").value.trim().replace(/^https?:\/\//, "").replace(/\/.*$/, "");
  if (!dom) { $("#ckHint").textContent = "先填要删除的域名"; return; }
  try {
    const cur = (await api("/api/settings")).site_cookies || {};
    const patch = {};
    Object.keys(cur).forEach((k) => { patch[k] = k === dom ? "" : "__keep__"; });
    await api("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ site_cookies: patch }) });
    $("#ckHint").textContent = "已删除 " + dom;
    loadSettings();
  } catch (err) { $("#ckHint").textContent = "删除失败：" + err.message; }
});

$("#saveSettings").addEventListener("click", async () => {
  const patch = {
    llm: {
      enabled: $("#llmEnabled").checked,
      base_url: $("#llmBase").value.trim(),
      chat_model: $("#llmChat").value.trim(),
      vision_model: $("#llmVision").value.trim()
    },
    ocr_lang: $("#ocrLang").value.trim() || "chi_sim+eng",
    per_source_limit: Number($("#perSource").value) || 8,
    result_limit: Number($("#resultLimit").value) || 120,
    max_keywords: Number($("#maxKw").value) || 12
  };
  const key = $("#llmKey").value.trim();
  if (key) patch.llm.api_key = key;
  const tok = $("#ghToken").value.trim();
  if (tok) patch.github_token = tok;
  try {
    await api("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(patch) });
    $("#saveHint").textContent = "已保存";
    setTimeout(() => ($("#saveHint").textContent = ""), 2000);
    loadSettings(); refreshStatus();
  } catch (err) { toast("保存失败：" + err.message); }
});

/* 退出登录 */
$("#logoutBtn").addEventListener("click", async () => {
  try { await api("/api/logout", { method: "POST" }); } catch (e) {}
  location.href = "/login";
});

/* ===================== 启动 ===================== */
async function refreshStatus() {
  const h = await api("/api/health");
  const llm = h.llm || {};
  const el = $("#engineStatus");
  const on = !!(llm.configured && llm.enabled);
  el.textContent = "渠道 " + h.sources + " 个 · 云端模型 " + (on ? "已启用" : "未启用（本地离线）");
  el.title = on
    ? "云端模型已启用：截图和线索会额外交给视觉大模型理解，关键词更准，代价是要把内容发到第三方模型接口"
    : "当前只用本地离线识别（tesseract OCR + 中文分词），截图和线索不出这台机器，速度快、零费用，但关键词没那么准。" +
      "想开：去「设置 → 云端模型」填 API Key 并勾上启用，点这里也能过去";
  el.style.cursor = "pointer";
  el.onclick = () => { location.hash = "#/settings"; };
}

(async function init() {
  try {
    const sess = await api("/api/session").catch(() => null);
    if (sess && sess.enabled && !sess.authenticated) {
      location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search + location.hash);
      return;
    }
    await loadSources();
    await refreshStatus();
    await loadEvents();
    await loadKeywordSuggestions();
    pollNotifications();
    setInterval(pollNotifications, 8000);
    // 地址栏路由：#/events/:id · #/collect · #/history · #/favorites · #/settings
    if (!location.hash) history.replaceState(null, "", "#/events");
    applyRoute();
  } catch (err) {
    toast("初始化失败：" + err.message);
  }
})();
