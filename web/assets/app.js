/* 公用：接口调用、导航、格式化、提示。所有页面共用。 */
const T = {
  esc(s) { return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); },
  async api(path, opts = {}) {
    const o = { method: opts.method || "GET", headers: {}, credentials: "same-origin" };
    if (opts.body !== undefined) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(opts.body); }
    let r;
    try { r = await fetch(path, o); } catch (e) { throw new Error("信号服务连不上，请稍后再试"); }
    if (r.status === 401 && !path.includes("/auth/login")) {
      location.href = "login.html?next=" + encodeURIComponent(location.pathname + location.search);
      throw new Error("请先登录");
    }
    const ct = r.headers.get("content-type") || "";
    const js = ct.includes("json") ? await r.json() : null;
    if (!r.ok) throw new Error((js && js.detail) || `请求失败（${r.status}）`);
    return js;
  },
  toast(msg, err = false) {
    const d = document.createElement("div");
    d.className = "toast" + (err ? " err" : "");
    d.textContent = msg;
    document.body.appendChild(d);
    setTimeout(() => d.remove(), err ? 5000 : 2600);
  },
  me: null,
  async shell(active) {
    const navs = [["index.html", "我的自选"], ["auction.html", "竞价抢筹"], ["signals.html", "信号中心"], ["board.html", "指标表现"], ["report.html", "自选日报"], ["review.html", "每日大盘复盘"], ["sectors.html", "板块热点"]];
    let me;
    try { me = (await T.api("/api/me")).user; } catch (e) { return null; }
    T.me = me;
    if (me.must_change_pw && !location.pathname.endsWith("account.html")) {
      location.href = "account.html#pw"; return null;
    }
    const admin = me.role === "admin";
    const side = document.getElementById("side");
    if (side) {
      side.innerHTML = `<div class="brand">做T信号</div>` +
        navs.map(([h, n]) => `<a class="nav ${active === h ? "on" : ""}" href="${h}">${n}</a>`).join("") +
        (admin ? `<a class="nav ${active === "quant.html" ? "on" : ""}" href="quant.html">量化 · 热点主线</a>` : "") +
        (admin ? `<a class="nav ${active === "dbl.html" ? "on" : ""}" href="dbl.html">量化 · 双涨停</a>` : "") +
        (admin ? `<a class="nav ${active === "bvol.html" ? "on" : ""}" href="bvol.html">量化 · 底部放量</a>` : "") +
        (admin ? `<div class="nav-sep small mute">管理</div>` +
          `<a class="nav ${active === "restricted.html" ? "on" : ""}" href="restricted.html">TRS股票限制名单</a>` +
          `<a class="nav ${active === "settings.html" ? "on" : ""}" href="settings.html">设置与运行状态</a>` +
          `<a class="nav ${active === "users.html" ? "on" : ""}" href="users.html">用户管理</a>` : "") +
        `<div class="me"><div class="avatar" aria-hidden="true">${T.esc(me.display_name.slice(0, 1))}</div>
          <div style="min-width:0"><a href="account.html" class="${active === "account.html" ? "on" : ""}" style="font-size:13px;font-weight:600;color:inherit" title="我的账号：资料、企业微信 @、修改密码">${T.esc(me.display_name)}</a>
          <div class="small mute">${admin ? "管理员" : "普通用户"} · <a href="account.html">我的账号</a> · <a href="#" id="logout">退出</a></div></div></div>`;
      side.querySelector("#logout").onclick = async e => { e.preventDefault(); await T.api("/api/auth/logout", { method: "POST" }); location.href = "login.html"; };
    }
    const tb = document.getElementById("tabbar");
    if (tb) {
      const mob = [["index.html", "自选"], ["auction.html", "竞价"], ["signals.html", "信号"], ["board.html", "指标"], ["report.html", "日报"], ["review.html", "复盘"], ["sectors.html", "板块"], ...(admin ? [["quant.html", "量化"], ["dbl.html", "双涨停"], ["bvol.html", "放量"], ["restricted.html", "TRS"], ["settings.html", "设置"]] : []), ["account.html", "我的"]];
      tb.innerHTML = mob.map(([h, n]) => `<a class="${active === h ? "on" : ""}" href="${h}">${n}</a>`).join("");
    }
    return me;
  },
  pct(x, d = 1) { if (x === null || x === undefined || isNaN(x)) return "—"; const v = (x * 100).toFixed(d); return (x > 0 ? "+" : "") + v + "%"; },
  pctc(x, d = 1) { if (x === null || x === undefined) return `<span class="mute">—</span>`; return `<span class="${x > 0 ? "up" : x < 0 ? "down" : ""}">${T.pct(x, d)}</span>`; },
  px(x) { return x === null || x === undefined ? "—" : Number(x).toFixed(2); },
  sc(x) { return x === null || x === undefined ? "—" : (x > 0 ? "+" : "") + Math.round(x); },
  scoreBar(x) {
    if (x === null || x === undefined) return `<span class="mute">—</span>`;
    const w = Math.min(Math.abs(x), 100) / 2, col = x >= 0 ? "var(--sell)" : "var(--buy)";
    const st = x >= 0 ? `left:50%;width:${w}%` : `left:${50 - w}%;width:${w}%`;
    return `<span class="bar" aria-hidden="true"><i style="${st};background:${col}"></i></span> <b class="num" style="color:${col};display:inline-block;width:36px;text-align:right">${T.sc(x)}</b>`;
  },
  labelPill(l) {
    const m = { "顶部区域": "sell-l", "偏顶": "sell-l", "底部区域": "buy-l", "偏底": "buy-l", "中性": "gray" };
    return `<span class="pill ${m[l] || "warn"}">${T.esc(l || "—")}</span>`;
  },
  sigPill(title, side) { return `<span class="pill ${side === "sell" ? "sell" : "buy"}">${T.esc(title)}</span>`; },
  qs(k) { return new URLSearchParams(location.search).get(k) || ""; },
  dialog(html, onMount) {
    const back = document.createElement("div");
    back.className = "dlg-back";
    back.innerHTML = `<div class="dlg" role="dialog" aria-modal="true">${html}</div>`;
    document.body.appendChild(back);
    const close = () => back.remove();
    back.addEventListener("click", e => { if (e.target === back) close(); });
    document.addEventListener("keydown", function k(e) { if (!back.isConnected) document.removeEventListener("keydown", k); else if (e.key === "Escape" && [...document.querySelectorAll(".dlg-back")].pop() === back) { close(); document.removeEventListener("keydown", k); } });
    onMount && onMount(back.querySelector(".dlg"), close);
    return close;
  },
  /* 大浮窗：看完关掉就回到原来的页面（位置、筛选都不变）。× / Esc / 点外面 / 浏览器后退都能关 */
  popup(title, onMount, onClose) {
    const back = document.createElement("div"), focus = document.activeElement, ov = document.body.style.overflow;
    back.className = "dlg-back";
    back.innerHTML = `<div class="pop" role="dialog" aria-modal="true" aria-label="${T.esc(title)}"><div class="pop-h"><b>${T.esc(title)}</b><span style="flex:1"></span><span class="small mute">Esc 关闭</span><button class="btn sm" data-x>✕ 关闭</button></div><div class="pop-b"></div></div>`;
    document.body.appendChild(back); document.body.style.overflow = "hidden";
    history.pushState({ pop: 1 }, "");
    let done = false;
    const close = fromBack => {
      if (done) return; done = true;
      document.removeEventListener("keydown", key); window.removeEventListener("popstate", pop);
      onClose && onClose();
      back.remove(); document.body.style.overflow = ov;
      if (focus && focus.focus) focus.focus({ preventScroll: true });
      if (fromBack !== true) history.back();
    };
    const key = e => { if (e.key === "Escape" && [...document.querySelectorAll(".dlg-back")].pop() === back) close(); };
    const pop = () => close(true);
    document.addEventListener("keydown", key); window.addEventListener("popstate", pop);
    back.addEventListener("click", e => { if (e.target === back) close(); });
    back.querySelector("[data-x]").onclick = () => close();
    onMount(back.querySelector(".pop-b"), close);
    return close;
  },
  /* 站内页面放进浮窗。浮窗里再点别的页面就在浮窗里走，左上角“‹ 返回”退一步，关掉回到最初的页面 */
  openPage(url) {
    const names = { "stock.html": "个股详情", "restricted.html": "TRS股票限制名单", "signals.html": "信号中心", "auction.html": "竞价抢筹", "report.html": "自选日报", "review.html": "每日大盘复盘",
      "settings.html": "设置与运行状态", "quant.html": "量化 · 热点主线", "dbl.html": "量化 · 双涨停", "bvol.html": "量化 · 底部放量", "index.html": "我的自选" };
    const nameOf = u => names[u.split(/[?#]/)[0].split("/").pop()] || "页面";
    window.closePage = T.popup(nameOf(url), box => {
      const head = box.parentElement.querySelector(".pop-h"), b = document.createElement("button"), f = document.createElement("iframe");
      b.className = "btn sm"; b.textContent = "‹ 返回"; b.hidden = true; head.prepend(b);
      let depth = -1;
      b.onclick = () => f.contentWindow.history.back();
      f.onload = () => {
        const w = f.contentWindow;
        if (w.location.href === "about:blank") return;
        const nv = w.performance.getEntriesByType("navigation")[0];
        depth = Math.max(0, depth + (nv && nv.type === "back_forward" ? -1 : nv && nv.type === "reload" ? 0 : 1));
        b.hidden = depth < 1; head.querySelector("b").textContent = f.title = nameOf(w.location.pathname);
        w.focus();
      };
      f.src = url; box.appendChild(f);
    }, () => { window.closePage = null; });
  },
  runText(run) {
    if (!run) return "今天还没有运行记录";
    const m = { ok: "已完成", warn: "已完成（有提醒）", failed: "失败", running: "运行中", skipped: "已跳过" };
    return `${run.task === "intraday" ? `${(run.started || "").slice(11, 16) || "盘中"} 估算` : "收盘算分"} ${m[run.status] || run.status}${run.note ? "：" + run.note : ""}`;
  },
};

/* 页面正文里点到别的页面（个股详情、限制名单、信号中心……）都用浮窗打开，关掉就回到原处（2026-12-24 用户）。
   左侧菜单、面包屑照旧整页切换；按住 Ctrl / ⌘ 或中键照旧开新标签 */
T.embed = window.self !== window.top;
if (T.embed) {
  document.documentElement.classList.add("embed");
  document.addEventListener("keydown", e => { if (e.key === "Escape" && !document.querySelector(".dlg-back")) try { window.parent.closePage(); } catch (x) { /* 不是浮窗 */ } }, true);
}
document.addEventListener("click", e => {
  const a = e.target.closest && e.target.closest("a[href]");
  if (!a || T.embed || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || a.target) return;
  const m = /^([a-z]+\.html)([?#]|$)/.exec(a.getAttribute("href"));
  if (!m || a.closest("#side,#tabbar,.crumb") || location.pathname.endsWith("/" + m[1]) || /^(login|account)/.test(m[1])) return;
  e.preventDefault(); T.openPage(a.getAttribute("href"));
});
/* 整页切换后按浏览器后退：回到离开时的滚动位置（内容是异步画的，浏览器自己恢复不了） */
(() => {
  const K = "scroll:" + location.pathname, nv = performance.getEntriesByType("navigation")[0];
  window.addEventListener("pagehide", () => { try { sessionStorage.setItem(K, String(window.scrollY)); } catch (e) { /* 只是记位置 */ } });
  if (!nv || nv.type !== "back_forward") return;
  let y = 0; try { y = +sessionStorage.getItem(K) || 0; } catch (e) { /* 同上 */ }
  if (!y) return;
  const t0 = Date.now(); let stop = false;
  ["wheel", "touchstart", "keydown", "mousedown"].forEach(n => window.addEventListener(n, () => { stop = true; }, { once: true, passive: true }));
  const go = () => { if (stop) return; if (document.documentElement.scrollHeight - innerHeight >= y) window.scrollTo(0, y); else if (Date.now() - t0 < 8000) setTimeout(go, 100); };
  go();
})();

/* 列表筛选：代码 / 名称 / 简拼（含多音字的其他读音）。和后端 instruments.matches 一致。 */
T.match = function (row, q) {
  q = (q || "").trim().toLowerCase();
  if (!q) return true;
  const sym = String(row.symbol || row.code || "").toLowerCase(), name = String(row.name || row.display_name || "").toLowerCase();
  const user = String(row.username || "").toLowerCase();
  return sym.includes(q) || name.includes(q) || user.includes(q) || String(row.abbr || "").split("|").some(v => v && v.includes(q));
};

/* 筛选框：输入即过滤（120ms 防抖），Esc 清空。返回取值函数。 */
T.filterBox = function (input, onChange) {
  let t = null;
  input.addEventListener("input", () => { clearTimeout(t); t = setTimeout(onChange, 120); });
  input.addEventListener("keydown", e => { if (e.key === "Escape" && input.value) { e.stopPropagation(); input.value = ""; onChange(); } });
  return () => input.value;
};

/* 详情页上一只 / 下一只用的顺序：列表页渲染时保存当前显示顺序。 */
T.saveNav = function (rows, from) {
  try { sessionStorage.setItem("tsignal.nav", JSON.stringify({ from, list: rows.map(r => ({ symbol: r.symbol, name: r.name, abbr: r.abbr || "" })) })); } catch (e) { }
};
T.loadNav = function () { try { return JSON.parse(sessionStorage.getItem("tsignal.nav") || "null"); } catch (e) { return null; } };

/* 实时现价：交易时段每 10 秒刷新一次，切回页面时立即刷新。onUpdate(quotes, live) */
T.liveQuotes = function (symbolsFn, onUpdate, url) {
  let timer = null, busy = false;
  async function tick() {
    clearTimeout(timer);
    if (document.hidden || busy) return;
    const syms = symbolsFn();
    if (!syms.length) return;
    busy = true;
    try {
      const base = typeof url === "function" ? url() : (url || "/api/quotes?");
      const r = await T.api(base + "symbols=" + encodeURIComponent(syms.join(",")));
      onUpdate(r.quotes, r.live);
      if (r.live) timer = setTimeout(tick, 10000);
    } catch (e) { timer = setTimeout(tick, 30000); }
    finally { busy = false; }
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) tick(); });
  return tick;
};
T.qtime = function (q) { return q && q.time ? q.time.slice(11, 19) : ""; };

// 因子分（2026-12-20 起）：全市场 49 个因子的 LightGBM 打分，股票池内百分位；≤ 20% 标“偏弱”。只标注，不拦截任何买入。
T.fx = function (fx) {
  if (!fx || fx.lgb == null) return "";
  const v = Math.round(fx.lgb * 100);
  const tip = `因子分 ${v}（${fx.date} 收盘，全市场排名百分位，越高越好）：49 个量价因子的模型打分。研究里最低 20% 之后几天平均跑输；只做参考，不影响买卖。`;
  return ` <span class="pill ${fx.low ? "warn" : "gray"}" title="${T.esc(tip)}">因子 ${v}${fx.low ? " 偏弱" : ""}</span>`;
};
T.fxTrack = async function (el, account, note) {
  if (!el) return;
  let d;
  try { d = await T.api("/api/fx/track?account=" + account); } catch (e) { el.hidden = true; return; }
  const rows = d.rows || [];
  const pct = v => v == null ? "—" : `<span class="${v > 0 ? "up" : v < 0 ? "down" : ""}">${v > 0 ? "+" : ""}${(v * 100).toFixed(2)}%</span>`;
  const sm = d.summary || {};
  const line = g => { const s = sm[g] || {}; return `<tr><td>${g === "偏弱" ? '<span class="pill warn">偏弱（≤ 20）</span>' : '<span class="pill gray">其他</span>'}</td><td class="r num">${s.n || 0}</td>
    <td class="r num">${pct(s.r5)}<div class="small mute">${s.n5 || 0} 笔满 5 天</div></td><td class="r num">${pct(s.ex5)}</td>
    <td class="r num">${pct(s.r10)}<div class="small mute">${s.n10 || 0} 笔满 10 天</div></td><td class="r num">${pct(s.ex10)}</td></tr>`; };
  el.hidden = false;
  el.innerHTML = `<h2>因子分跟踪 <span class="small mute">只标注、不拦截：每笔买入记下买入前一个交易日收盘的因子分，看之后 5 / 10 个交易日的涨跌${note ? "；" + T.esc(note) : ""}</span></h2>
    ${rows.length ? `<div class="scroll"><table class="tight"><thead><tr><th>分组</th><th class="r">笔数</th><th class="r">5 日涨跌</th><th class="r">5 日比大盘</th><th class="r">10 日涨跌</th><th class="r">10 日比大盘</th></tr></thead>
    <tbody>${line("偏弱")}${line("其他")}</tbody></table></div>
    <details style="margin-top:8px"><summary class="small">逐笔（${rows.length} 笔）</summary><div class="scroll" style="max-height:320px"><table class="tight">
    <thead><tr><th>买入日</th><th>股票</th><th class="r">因子分</th><th class="r">5 日</th><th class="r">10 日</th></tr></thead><tbody>
    ${rows.map(r => `<tr><td class="small">${r.date.slice(5)}</td><td><a href="stock.html?s=${r.symbol}">${T.esc(r.name)}</a></td>
      <td class="r num">${r.lgb == null ? "—" : `<span class="pill ${r.low ? "warn" : "gray"}">${Math.round(r.lgb * 100)}</span>`}</td><td class="r num">${pct(r.r5)}</td><td class="r num">${pct(r.r10)}</td></tr>`).join("")}
    </tbody></table></div></details>` : '<p class="small mute">还没有记录：从开始打分那天起，账户每笔买入都会记下来。</p>'}
    <p class="small mute" style="margin-top:6px">涨跌按买入价算到之后第 5 / 10 个交易日收盘（复权）；“比大盘”= 减去同期全市场股票平均涨跌。${d.at ? "更新于 " + T.esc(d.at.slice(5, 16)) : ""}</p>`;
};
