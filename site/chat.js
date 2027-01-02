/* 学习站聊天窗口：右下角按钮 → 和自己电脑上的 Claude 说话（nginx 给每个页面自动加上这个脚本）。
   消息走同源 /_chat/（转到做T系统 /api/relay/，要管理员登录），电脑上的 claude-bridge.py 主动来取、边答边传。 */
(() => {
if (window.top !== window.self || document.getElementById('cc-host')) return;
const API = '/_chat/', LS = 'cc-chat';
const load = () => { try { return JSON.parse(localStorage.getItem(LS)) || {}; } catch (e) { return {}; } };
const save = () => { try { localStorage.setItem(LS, JSON.stringify(S)); } catch (e) { /* 只是记住上次的会话 */ } };
const S = { chat: '', page: true, sent: '', ...load() };
const newId = () => 'c-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
if (!S.chat) S.chat = newId();
const host = document.createElement('div'); host.id = 'cc-host';
const root = host.attachShadow({ mode: 'open' });
root.innerHTML = `<style>
:host{color-scheme:light dark;--bg:light-dark(#fff,#17171a);--ink:light-dark(#17171a,#ecebe7);--mute:light-dark(#5b5b63,#a4a3a9);--line:light-dark(#e3e1dc,#34333a);--soft:light-dark(#f5f3ef,#222227);--red:light-dark(#c3161d,#e8494f)}
:host-context([data-theme=light]){color-scheme:light}:host-context([data-theme=dark]){color-scheme:dark}
*{box-sizing:border-box}button,textarea{font:inherit;color:inherit}
[hidden]{display:none!important}
.fab{position:fixed;right:max(16px,env(safe-area-inset-right));bottom:calc(18px + env(safe-area-inset-bottom));z-index:2147483000;height:52px;padding:0 20px;border:0;border-radius:26px;background:var(--red);color:#fff;font:600 16px/1 "PingFang SC","Microsoft YaHei",system-ui,sans-serif;box-shadow:0 4px 16px rgba(0,0,0,.28);cursor:pointer}
.box{position:fixed;right:20px;bottom:20px;z-index:2147483001;width:min(430px,calc(100vw - 40px));height:min(720px,calc(100dvh - 40px));display:flex;flex-direction:column;background:var(--bg);color:var(--ink);border:1px solid var(--line);border-radius:14px;box-shadow:0 12px 40px rgba(0,0,0,.3);overflow:hidden;font:16px/1.65 "PingFang SC","Hiragino Sans GB","Microsoft YaHei",system-ui,sans-serif}
header{display:flex;align-items:center;gap:6px;padding:10px 10px 10px 16px;border-bottom:1px solid var(--line);flex:none}
header b{font-size:16px}.st{font-size:13px;color:var(--mute);flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.st i{display:inline-block;width:8px;height:8px;border-radius:50%;background:#9a9aa0;margin:0 5px 1px 6px}.st.on i{background:#1ea65f}
.ib{min-width:44px;height:40px;border:0;background:none;border-radius:8px;cursor:pointer;font-size:14px;padding:0 8px}.ib:hover{background:var(--soft)}
.log{flex:1;overflow:auto;overscroll-behavior:contain;padding:14px 16px;display:flex;flex-direction:column;gap:14px}
.u{align-self:flex-end;max-width:86%;background:var(--red);color:#fff;border-radius:14px 14px 4px 14px;padding:8px 13px;white-space:pre-wrap;overflow-wrap:anywhere}
.a{overflow-wrap:anywhere;min-width:0}.a>:first-child{margin-top:0}.a>:last-child{margin-bottom:0}
.a p{margin:0 0 .7em}.a h4{margin:1em 0 .35em;font-size:1.05em}.a ul,.a ol{margin:0 0 .7em;padding-left:1.35em}.a li{margin:.2em 0}.a code{background:var(--soft);padding:1px 5px;border-radius:4px;font-size:.9em}.a pre{background:var(--soft);padding:10px;border-radius:8px;overflow:auto;font-size:13.5px}.a pre code{padding:0;background:none}
.a .t{overflow-x:auto;margin:0 0 .7em}.a table{border-collapse:collapse;font-size:14.5px}.a th,.a td{border:1px solid var(--line);padding:5px 9px;text-align:left}.a a{color:var(--red)}.a blockquote{margin:0 0 .7em;padding-left:12px;border-left:3px solid var(--line);color:var(--mute)}
.err{color:var(--red);font-size:14px}.dim{color:var(--mute);font-size:14px}
.chips{display:flex;flex-wrap:wrap;gap:8px}.chips button,.btn{border:1px solid var(--line);background:var(--bg);border-radius:18px;padding:8px 14px;cursor:pointer;font-size:14.5px;text-align:left;min-height:40px}.btn.p{background:var(--red);border-color:var(--red);color:#fff}
footer{flex:none;border-top:1px solid var(--line);padding:8px 12px calc(10px + env(safe-area-inset-bottom))}
.ctx{display:flex;align-items:center;gap:7px;font-size:13px;color:var(--mute);min-height:30px;cursor:pointer}.ctx span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.ctx input{width:18px;height:18px;accent-color:var(--red);flex:none}
.row{display:flex;gap:8px;align-items:flex-end}textarea{flex:1;min-width:0;resize:none;max-height:140px;border:1px solid var(--line);border-radius:12px;padding:9px 12px;background:var(--bg);font-size:16px;line-height:1.5}textarea:focus-visible,button:focus-visible{outline:2px solid var(--red);outline-offset:1px}
.send{height:44px;padding:0 16px;border:0;border-radius:12px;background:var(--red);color:#fff;cursor:pointer;flex:none}.send:disabled{opacity:.45}
.set{padding:16px;overflow:auto;flex:1}.set ol{padding-left:1.3em}.set li{margin:.6em 0}.cmd{display:block;background:var(--soft);border-radius:8px;padding:10px;font:13.5px/1.5 ui-monospace,Menlo,Consolas,monospace;overflow-wrap:anywhere;user-select:all;margin-top:6px}
.old{display:block;width:100%;text-align:left;border:0;border-bottom:1px solid var(--line);background:none;padding:12px 2px;cursor:pointer}.old small{display:block;color:var(--mute)}
@media(max-width:600px){.box{inset:0 0 auto 0;width:100%;height:var(--vh,100dvh);border:0;border-radius:0}}
</style>
<button class="fab" aria-haspopup="dialog">问 Claude</button>
<section class="box" role="dialog" aria-label="和电脑上的 Claude 聊天" hidden>
<header><b>Claude</b><span class="st"><i></i><span></span></span><button class="ib" data-a="new">新对话</button><button class="ib" data-a="old">记录</button><button class="ib" data-a="set">连接</button><button class="ib" data-a="x" aria-label="关闭">✕</button></header>
<div class="log" aria-live="polite"></div><div class="set" hidden></div>
<footer><label class="ctx"><input type="checkbox"><span></span></label><div class="row"><textarea rows="1" maxlength="4000" placeholder="问点什么…" aria-label="输入问题"></textarea><button class="send">发送</button></div></footer></section>`;
document.body.appendChild(host);
const $ = q => root.querySelector(q), log = $('.log'), ta = $('textarea'), send = $('.send'), set = $('.set'), foot = $('footer');
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const inl = s => esc(s).replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<i>$2</i>')
  .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
function md(src) {
  const out = [], L = String(src || '').replace(/\r/g, '').split('\n'); let i = 0;
  const isT = k => /^\s*\|.*\|\s*$/.test(L[k] || ''), cells = x => x.trim().replace(/^\||\|$/g, '').split('|').map(c => inl(c.trim()));
  while (i < L.length) {
    const x = L[i];
    if (/^\s*```/.test(x)) { const b = []; i++; while (i < L.length && !/^\s*```/.test(L[i])) b.push(L[i++]); i++; out.push(`<pre><code>${esc(b.join('\n'))}</code></pre>`); continue; }
    if (isT(i) && /^\s*\|[\s:|-]+\|\s*$/.test(L[i + 1] || '')) { const h = cells(x); i += 2; const r = []; while (isT(i)) r.push(cells(L[i++])); out.push(`<div class="t"><table><tr>${h.map(c => `<th>${c}</th>`).join('')}</tr>${r.map(q => `<tr>${q.map(c => `<td>${c}</td>`).join('')}</tr>`).join('')}</table></div>`); continue; }
    if (/^#{1,6}\s/.test(x)) { out.push(`<h4>${inl(x.replace(/^#+\s*/, ''))}</h4>`); i++; continue; }
    if (/^\s*([-*•]|\d+[.、)])\s+/.test(x)) { const ol = /^\s*\d/.test(x), b = []; while (i < L.length && /^\s*([-*•]|\d+[.、)])\s+/.test(L[i])) b.push(`<li>${inl(L[i++].replace(/^\s*([-*•]|\d+[.、)])\s+/, ''))}</li>`); out.push(ol ? `<ol start="${parseInt(x.trim(), 10) || 1}">${b.join('')}</ol>` : `<ul>${b.join('')}</ul>`); continue; }
    if (/^>\s?/.test(x)) { const b = []; while (/^>\s?/.test(L[i] || '')) b.push(inl(L[i++].replace(/^>\s?/, ''))); out.push(`<blockquote>${b.join('<br>')}</blockquote>`); continue; }
    if (/^\s*(---+|\*\*\*+)\s*$/.test(x) || !x.trim()) { i++; continue; }
    const b = []; while (i < L.length && L[i].trim() && !/^\s*(```|#{1,6}\s|([-*•]|\d+[.、)])\s+|>)/.test(L[i]) && !isT(i)) b.push(inl(L[i++])); if (!b.length) b.push(inl(L[i++])); out.push(`<p>${b.join('<br>')}</p>`);
  }
  return out.join('');
}
async function api(path, body) {
  const r = await fetch(API + path, body === undefined ? { cache: 'no-store' } : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (r.status === 401 || r.status === 403) throw new Error('登录过期了，请先重新登录做T系统再刷新');
  if (!r.ok) { let m = ''; try { m = (await r.json()).detail; } catch (e) { /* 不是 JSON */ } throw new Error(typeof m === 'string' && m ? m : '服务器没有回应，稍后再试'); }
  return r;
}
/* 正在看的那一节：屏幕中间所在、内容够长的最小区块 */
function page() {
  const y = innerHeight / 2, t = document.title;
  let best = null;
  for (const e of document.querySelectorAll('main section,main article,section,article,.ch')) {
    const r = e.getBoundingClientRect(); if (r.top > y || r.bottom < y || r.height < 200) continue;
    const n = (e.innerText || '').trim().length; if (n > 300 && (!best || r.height < best.h)) best = { e, h: r.height };
  }
  const e = best ? best.e : document.querySelector('main') || document.body, h = best && e.querySelector('h1,h2,h3');
  return { title: t + (h ? ' · ' + h.innerText.trim().replace(/\s+/g, ' ').slice(0, 60) : ''), page: (e.innerText || '').trim().replace(/\n{3,}/g, '\n\n').slice(0, 7500) };
}
let M = [], st = {}, timer = null, busy = false, view = 'log';
const chk = $('.ctx input'); chk.checked = S.page; chk.onchange = () => { S.page = chk.checked; S.sent = ''; save(); };
function draw(force) {
  const low = log.scrollHeight - log.scrollTop - log.clientHeight < 80;
  log.innerHTML = M.length ? M.map(m => m.role === 'user' ? `<div class="u">${esc(m.text)}</div>` :
    `<div class="a">${md(m.text)}${m.status === 'queued' ? `<span class="dim">${st.online ? '电脑收到了，马上回答…' : '已排队，等电脑上线（10 分钟内有效）…'}</span>` : m.status === 'running' && !m.text ? '<span class="dim">正在想…</span>' : m.status === 'error' ? `<p class="err">${esc(m.error || '出错了')}</p>` : m.status === 'cancelled' ? '<p class="dim">已停止</p>' : ''}</div>`).join('')
    : st.paired === false ? `<p>这里直接连你自己电脑上的 Claude。先在电脑上连一次，之后手机上就能用。</p><div><button class="btn p" data-a="set">怎么连接</button></div>`
    : `<p class="dim">可以问正在看的这一节，也可以聊别的。</p><div class="chips">${['用大白话讲讲这一节', '这一节最容易误解的是什么？', '举一个最近的 A 股例子', '出 3 道题考考我'].map(x => `<button data-q="${x}">${x}</button>`).join('')}</div>`;
  if (low || force) log.scrollTop = log.scrollHeight;
  busy = M.some(m => m.status === 'queued' || m.status === 'running'); send.textContent = busy ? '停止' : '发送';
  const s = $('.st'); s.classList.toggle('on', !!st.online); s.lastElementChild.textContent = st.paired === undefined ? '' : st.online ? `${st.host || '电脑'} 在线` : st.paired ? '电脑不在线' : '还没连接';
}
async function poll() {
  clearTimeout(timer); if ($('.box').hidden) return;
  try {
    const open = M.find(m => m.status === 'queued' || m.status === 'running'), after = open ? open.id - 1 : M.length ? M[M.length - 1].id : 0, c = S.chat;
    const d = await (await api(`messages?chat=${encodeURIComponent(c)}&after=${after}`)).json(); if (c !== S.chat) return;
    st = d; const before = JSON.stringify([M, st.online, st.paired, st.host]), was = draw.k;
    for (const r of d.rows) { const i = M.findIndex(m => m.id === r.id); i < 0 ? M.push(r) : M[i] = r; }
    draw.k = JSON.stringify([M, st.online, st.paired, st.host]); if (draw.k !== was || before !== draw.k) draw(was === undefined);
  } catch (e) { const s = $('.st'); s.classList.remove('on'); s.lastElementChild.textContent = e.message; }
  if (!document.hidden) timer = setTimeout(poll, busy ? 1000 : 6000);
}
async function ask(q, ctx) {
  q = (q ?? ta.value).trim(); if (!q || busy) return;
  const b = { chat: S.chat, text: q };
  if (S.page || ctx) { const p = ctx || page(), k = S.chat + '|' + location.pathname + '|' + p.title; if (k !== S.sent) { Object.assign(b, p); S.sent = k; } }
  send.disabled = true;
  try { await api('ask', b); ta.value = ''; ta.style.height = ''; save(); await poll(); log.scrollTop = log.scrollHeight; }
  catch (e) { S.sent = ''; log.insertAdjacentHTML('beforeend', `<p class="err">${esc(e.message)}</p>`); log.scrollTop = log.scrollHeight; }
  send.disabled = false;
}
function show(v) { view = v; log.hidden = v !== 'log'; foot.hidden = v !== 'log'; set.hidden = v === 'log'; }
function settings(again) {
  if (view === 'set' && again !== true) return show('log');
  show('set'); const win = /Win/.test(navigator.platform), mob = matchMedia('(max-width:600px)').matches, py = win ? 'py' : 'python3', f = win ? '%USERPROFILE%\\Downloads\\claude-bridge.py' : '~/Downloads/claude-bridge.py';
  set.innerHTML = `<p><b>${st.online ? `已连接：${esc(st.host || '电脑')}` : st.paired ? '电脑现在不在线' : '还没有连接电脑'}</b></p>${mob ? '<p>请在电脑的浏览器里打开学习站，点这里完成连接。</p>' : ''}
  <ol><li>电脑上装好 Claude Code，在终端运行 <code>claude</code> 登录一次。装过就跳过。</li>
  <li><button class="btn p" data-a="pair">下载连接程序</button><br><span class="dim">里面有配对密钥，不要发给别人。重新下载后，旧的就失效。</span></li>
  <li>打开终端，运行：<code class="cmd">${esc(`${py} ${f}`)}</code></li>
  ${win ? '' : `<li>想以后自动在后台运行：<code class="cmd">${esc(`${py} ${f} --install`)}</code></li>`}</ol>
  <p class="dim">电脑要开着、没有睡眠、能上网。这里的 Claude 只能搜索和打开网页，不能看或改电脑里的文件。用的是你自己的 Claude 账号额度。</p>
  ${st.paired ? '<button class="btn" data-a="unpair">断开这台电脑</button>' : ''} <button class="btn" data-a="back">返回聊天</button>`;
}
async function old() {
  if (view === 'old') return show('log');
  show('old'); set.innerHTML = '<p class="dim">正在读取…</p>';
  try { const d = await (await api('chats')).json(); set.innerHTML = (d.rows.map(r => `<button class="old" data-c="${esc(r.chat)}">${esc((r.first || '（空）').slice(0, 60))}<small>${esc(new Date(r.at.replace(' ', 'T') + 'Z').toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }))}</small></button>`).join('') || '<p class="dim">还没有聊过。</p>') + `<p><button class="btn" data-a="back">返回聊天</button>${M.length ? ' <button class="btn" data-a="del">删除当前对话</button>' : ''}</p>`; }
  catch (e) { set.innerHTML = `<p class="err">${esc(e.message)}</p><button class="btn" data-a="back">返回聊天</button>`; }
}
function go(id) { S.chat = id; S.sent = ''; save(); M = []; draw.k = undefined; show('log'); draw(true); poll(); }
const A = { x: () => toggle(false), new: () => go(newId()), old, set: settings, back: () => { show('log'); poll(); },
  pair: async () => { try { const b = await (await api('pair', {})).blob(), a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = 'claude-bridge.py'; root.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); st.paired = true; } catch (e) { alertIn(e.message); } },
  unpair: async () => { try { await api('unpair', {}); st = { paired: false }; settings(true); } catch (e) { alertIn(e.message); } },
  del: async () => { try { await api('delete', { chat: S.chat }); go(newId()); } catch (e) { alertIn(e.message); } } };
const alertIn = m => set.insertAdjacentHTML('afterbegin', `<p class="err">${esc(m)}</p>`);
root.addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.dataset.a) A[b.dataset.a](); else if (b.dataset.q) ask(b.dataset.q); else if (b.dataset.c) go(b.dataset.c);
});
function toggle(on) {
  $('.box').hidden = !on; $('.fab').hidden = on;
  if (on) { $('.ctx span').textContent = '带上正在看的：' + page().title; draw(true); poll(); if (!matchMedia('(max-width:600px)').matches) ta.focus(); } else { clearTimeout(timer); $('.fab').focus(); }
}
$('.fab').onclick = () => toggle(true);
/* 页面里的按钮可以直接提问：dispatchEvent(new CustomEvent('cc-ask', { detail: { q, title, page } }))。电脑没连上就先把问题填好 */
addEventListener('cc-ask', async e => {
  const d = e.detail || {}; show('log'); toggle(true); await poll();
  if (!st.paired || busy) { ta.value = d.q; return; }
  ask(d.q, { title: String(d.title || '').slice(0, 120), page: String(d.page || '').slice(0, 7500) });
});
send.onclick = async () => { if (!busy) return ask(); try { await api('cancel', { chat: S.chat }); } catch (e) { /* 下次轮询会显示状态 */ } poll(); };
ta.oninput = () => { ta.style.height = 'auto'; ta.style.height = Math.min(140, ta.scrollHeight + 2) + 'px'; };
ta.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !matchMedia('(pointer:coarse)').matches) { e.preventDefault(); ask(); } };
root.addEventListener('keydown', e => { e.stopPropagation(); if (e.key === 'Escape') toggle(false); });
document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
if (window.visualViewport) { const f = () => $('.box').style.setProperty('--vh', visualViewport.height + 'px'); visualViewport.addEventListener('resize', f); f(); }
})();
