/* 大盘情绪卡片（每日大盘复盘页用；数据来自 /api/reviews 的 market，算法见 app/marketmood.py） */
const MK_C = { "冰点": "#1A73E8", "启动": "#12A4AF", "发酵": "#E37400", "高潮": "#D93025", "分歧": "#A142F4", "退潮": "#188038" };
const mkPc = (x, d = 1) => x === null || x === undefined ? "—" : `<span style="color:${x > 0 ? "var(--up)" : x < 0 ? "var(--down)" : "inherit"}">${x > 0 ? "+" : ""}${Number(x).toFixed(d)}%</span>`;
(function () {
  const st = document.createElement("style");
  st.textContent = `.tier-h{display:flex;align-items:center;gap:8px}
  .tier-b{display:inline-block;color:#fff;border-radius:12px;padding:2px 10px;font-size:12px;font-weight:600}
  .mood-b{display:inline-block;color:#fff;border-radius:10px;padding:1px 8px;font-size:12px}
  .trail5{display:inline-flex;gap:3px;vertical-align:middle}
  .trail5 span{display:inline-flex;flex-direction:column;align-items:center;min-width:34px;padding:2px 3px;border-radius:5px;color:#FFF;font-size:11px;line-height:1.25}
  .trail5 span em{font-style:normal;font-size:10px;opacity:.85}
  .trail5 span.now{outline:2px solid var(--ink);outline-offset:1px}
  .mk-t td,.mk-t th{padding:4px 8px} .mk-t th{font-weight:600;color:var(--mute);font-size:12px;text-align:left}
  .ch-up{color:var(--up)} .ch-dn{color:var(--down)}
  .mtbl{width:100%;font-size:12.5px;border-collapse:collapse} .mtbl td{padding:4px 6px;border-bottom:1px solid var(--line2)} .mtbl td.r,.mtbl th.r{text-align:right}
  .mtbl th{font-weight:600;color:var(--mute);text-align:left;padding:4px 6px;border-bottom:1px solid var(--line2);font-size:12px}
  .sc-line{font-size:13.5px;line-height:1.7}`;
  document.head.appendChild(st);
})();

function marketCard(m) {
  if (!m || m.error) return `<div class="small mute" style="padding:12px 16px">大盘情绪暂时算不出来${m && m.error ? "：" + T.esc(m.error) : ""}</div>`;
  const t = m.today, p = m.prev || {}, ch = t.ch || {}, ps = t.parts || {};
  const arrow = k => ch[k] == null ? `<span class="mute">—</span>` : ch[k] > 0 ? `<span class="ch-up">▲ 变好</span>` : ch[k] < 0 ? `<span class="ch-dn">▼ 变差</span>` : `<span class="mute">持平</span>`;
  const sc = k => ps[k] == null ? "" : `<span class="num ${ps[k] < 0 ? "ch-dn" : ""}">${ps[k] > 0 ? "+" : ""}${ps[k]}</span>`;
  const relay = x => x.n_yz ? `平均 ${mkPc(x.prem, 2)}，晋级率 ${x.promo}%，大面 ${x.big} 只` : "—";
  const vol = x => x.vr == null ? "—" : `${x.vr} 倍<span class="small mute">（比 20 日均量）</span>`;
  const brd = x => x.up == null ? `<span class="mute">暂无（12-11 起每天存）</span>` : `涨 ${x.n_up} / 跌 ${x.n_down}<span class="small mute">（上涨 ${x.up}%）</span>`;
  const row = (name, a, b, k, k2, sk) => `<tr><td>${name}</td><td>${a}</td><td class="mute">${b}</td><td>${k2 ? `<span class="small mute">平均 </span>` : ""}${arrow(k)}${k2 ? `<span class="small mute">　晋级率 </span>${arrow(k2)}` : ""}</td><td class="r">${sc(sk || k)}</td></tr>`;
  const trail = (m.trail || []).slice(-5).map(([d, st, note], i, a) => `<span class="${i === a.length - 1 ? "now" : ""}" style="background:${MK_C[st] || "#BBB"}" title="${d} ${st}${note ? "：" + T.esc(note) : ""}"><em>${d.slice(5)}</em>${st}</span>`).join("");
  const dirc = m.dir == null ? "" : m.dir > 15 ? "ch-up" : m.dir < -15 ? "ch-dn" : "mute";
  const hist = m.hist.slice().reverse().map(h => `<tr><td>${h.date.slice(5)}</td><td><span class="mood-b" style="background:${MK_C[h.stage]}">${h.stage}</span></td>
      <td class="r num" title="${T.esc(Object.entries(h.parts || {}).map(([k, v]) => k + " " + v).join("，"))}">${h.temp}</td><td>${T.esc(h.dir_txt)}${h.dir == null ? "" : `<span class="small mute"> ${h.dir > 0 ? "+" : ""}${h.dir}</span>`}</td>
      <td class="r num">${h.zt}</td><td class="r num">${h.dt}</td><td class="r num">${h.zbr == null ? "—" : h.zbr + "%"}</td><td class="r num">${h.lb}</td>
      <td class="r num">${h.prem == null ? "—" : mkPc(h.prem, 2)}</td><td class="r num">${h.promo == null ? "—" : h.promo + "%"}</td><td class="r num">${h.big}</td>
      <td class="r num">${h.vr == null ? "—" : h.vr}</td><td class="r num">${h.up == null ? "—" : h.up + "%"}</td><td class="small mute" style="white-space:normal;min-width:160px">${T.esc(h.note || "")}</td></tr>`).join("");
  return `<h2 class="tier-h" style="flex-wrap:wrap"><span class="tier-b" style="background:#202124">大盘情绪</span>
      <span class="mood-b" style="background:${MK_C[m.stage]};font-size:13px">${m.stage}</span>
      <b class="num">${m.temp}°</b><span class="${dirc}">比昨天${T.esc(m.dir_txt)}${m.dir == null ? "" : `（${m.dir > 0 ? "+" : ""}${m.dir}）`}</span>
      <span class="trail5" style="margin-left:6px">${trail}</span>
      <span class="small mute">${m.live ? "盘中实时" : m.date.slice(5) + " 收盘"}${p.date ? ` · 对比 ${p.date.slice(5)}` : ""}</span></h2>
    <div class="scroll"><table class="mk-t" style="width:100%"><thead><tr><th>指标</th><th>今天</th><th>昨天</th><th>和昨天比</th><th class="r">温度得分</th></tr></thead><tbody>
      ${row("涨停家数", `<b>${t.zt}</b>`, p.zt ?? "—", "涨停")}
      ${row("最高连板", `<b>${t.lb} 板</b>${t.lb_names && t.lb_names.length ? `<span class="small mute">（${T.esc(t.lb_names.join("、"))}）</span>` : ""}`, p.lb != null ? p.lb + " 板" : "—", "高度")}
      ${row("昨日涨停今日", relay(t), p.date ? relay(p) : "—", "接力", "晋级率")}
      ${row("炸板率", t.zbr == null ? "—" : `<b>${t.zbr}%</b>`, p.zbr == null ? "—" : p.zbr + "%", "炸板")}
      ${row("两市成交", vol(t), p.date ? vol(p) : "—", "成交")}
      ${row("涨跌家数", brd(t), p.date ? brd(p) : "—", "涨跌")}
      ${row("跌停家数", `<b>${t.dt}</b>`, p.dt ?? "—", "跌停")}
    </tbody></table></div>
    <div class="sc-line" style="padding:6px 16px 0"><b>怎么做：</b>${T.esc(m.advice)}${m.note ? `<span class="small mute">（${T.esc(m.note)}）</span>` : ""}</div>
    <details style="padding:6px 16px 12px"><summary class="small" style="cursor:pointer">近 10 个交易日 · 怎么算的</summary>
      <div class="scroll" style="margin-top:6px"><table class="mtbl"><thead><tr><th>日期</th><th>阶段</th><th class="r">温度</th><th>方向</th><th class="r">涨停</th><th class="r">跌停</th><th class="r">炸板率</th><th class="r">最高板</th><th class="r">昨涨停今日</th><th class="r">晋级率</th><th class="r">大面</th><th class="r">成交放大</th><th class="r">上涨占比</th><th>说明</th></tr></thead><tbody>${hist}</tbody></table></div>
      <p class="small mute" style="margin-top:6px">温度（满分 100）：涨停家数 20（按对数，30 家 0 分、100 家 15 分、150 家满）、最高连板 15（按对数，10 板满；比前一天被打下两板以上扣 3）、昨日涨停今日 25（平均涨跌 12、晋级率 8、大面少 5）、炸板率 10（15% 以下满，45% 以上 0）、两市成交 15（比 20 日均量 0.8 倍 0 分、1.2 倍满）、涨跌家数 15（上涨占 30% 0 分、70% 满；没有数据给一半）；跌停 5 家以内不扣、30 家扣满 20。
      方向：七项逐一和前一天比，变好 / 变差 / 持平，按权重（涨停 20、高度 15、接力 15、晋级率 10、炸板 10、成交 10、涨跌家数 10、跌停 10）加权成 −100～100，高于 15 算升温、低于 −15 算降温。
      阶段：温度在哪个区间（15 / 40 / 70）加上升温还是降温，定当天数字单看像哪个阶段；温度 80 以上只是小幅变差仍算高潮，高潮要有 5 板以上；跌停 20 家以上且多于涨停直接算退潮；最后按 冰点→启动→发酵→高潮→分歧→退潮 的顺序走，不跳。门槛是经验值，不是养家原话。</p></details>`;
}

/* 当天 Claude 识别的主线（复盘任务写在 study_market 里的 theme / mainlines） */
function mainlineCard(x) {
  if (!x) return "";
  const ms = Array.isArray(x.mainlines) ? x.mainlines : null;
  const items = ms ? (ms.length ? ms.map(m => `<div class="sc-line"><b>${T.esc(m.name || "")}</b>${m.board ? ` <span class="small mute">${T.esc(m.board)}</span>` : ""}`
      + (m.days ? ` <span class="small">第 ${m.days} 天</span>` : "") + (m.lead ? ` <span class="small">龙头 ${T.esc(m.lead)}</span>` : "")
      + (m.reason ? `<span class="small mute">　${T.esc(m.reason)}</span>` : "") + `</div>`).join("") : `<div class="sc-line mute">今天没有明确主线</div>`)
    : `<div class="sc-line"><b>${T.esc(x.theme || "—")}</b></div>`;
  return `<h2 class="tier-h" style="flex-wrap:wrap"><span class="tier-b" style="background:#1A73E8">当日热点主线</span><span class="small mute">Claude 盘后复盘时认定的全市场主线</span></h2>
    <div style="padding:2px 16px 12px">${items}${x.note && ms && ms.length ? `<div class="small mute" style="margin-top:4px">${T.esc(x.note)}</div>` : ""}</div>`;
}
