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
    const navs = [
      ["index.html", "我的自选"], ["signals.html", "信号中心"], ["board.html", "信号排行榜"],
      ["settings.html", "设置与运行状态"],
    ];
    let me;
    try { me = (await T.api("/api/me")).user; } catch (e) { return null; }
    T.me = me;
    if (me.must_change_pw && !location.pathname.endsWith("settings.html")) {
      location.href = "settings.html#pw"; return null;
    }
    const side = document.getElementById("side");
    if (side) {
      side.innerHTML = `<div class="brand">做T信号</div>` +
        navs.map(([h, n]) => `<a class="nav ${active === h ? "on" : ""}" href="${h}">${n}</a>`).join("") +
        (me.role === "admin" ? `<a class="nav ${active === "users.html" ? "on" : ""}" href="users.html">用户管理 <span class="tag">管理员</span></a>` : "") +
        `<div class="me"><div class="avatar" aria-hidden="true">${T.esc(me.display_name.slice(0, 1))}</div>
          <div style="min-width:0"><div style="font-size:13px;font-weight:600">${T.esc(me.display_name)}</div>
          <div class="small mute">${me.role === "admin" ? "管理员" : "普通用户"} · <a href="#" id="logout">退出</a></div></div></div>`;
      side.querySelector("#logout").onclick = async e => { e.preventDefault(); await T.api("/api/auth/logout", { method: "POST" }); location.href = "login.html"; };
    }
    const tb = document.getElementById("tabbar");
    if (tb) {
      const mob = [["index.html", "自选"], ["signals.html", "今日信号"], ["board.html", "排行榜"], ["settings.html", "我的"]];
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
    document.addEventListener("keydown", function k(e) { if (e.key === "Escape") { close(); document.removeEventListener("keydown", k); } });
    onMount && onMount(back.querySelector(".dlg"), close);
    return close;
  },
  runText(run) {
    if (!run) return "今天还没有运行记录";
    const m = { ok: "已完成", warn: "已完成（有提醒）", failed: "失败", running: "运行中", skipped: "已跳过" };
    return `${run.task === "intraday" ? "14:30 估算" : "收盘算分"} ${m[run.status] || run.status}${run.note ? "：" + run.note : ""}`;
  },
};
