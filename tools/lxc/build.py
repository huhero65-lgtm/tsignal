"""《龙行刺情绪周期》学习页：以养家心法页面为引擎模板，换上本书内容和工具。
python3 tools/lxc/build.py [claude.ai 版链接]
养家页的验证预测、对练、问 Claude、自测出新题、手机中转、两端同步都原样沿用（只是 localStorage 前缀换成 lx_、
服务器上的行 id 换成 longxingci-*）；养家专属的图和工具去掉，换成双周期引擎和本书各章工具（tools/lxc/lx.js）。"""
import html, json, re, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import content as C

ROOT = pathlib.Path(__file__).resolve().parents[2]
T = (ROOT / 'site/books/yangjia/index.html').read_text(encoding='utf-8')
LXJS = (ROOT / 'tools/lxc/lx.js').read_text(encoding='utf-8')
CLAUDE_URL = sys.argv[1] if len(sys.argv) > 1 else ''
BOOK_ID, TITLE = 'longxingci', '龙行刺情绪周期'
CN = ['', '一', '二', '三', '四', '五', '六', '七', '八', '九', '十']
esc = lambda s: html.escape(str(s), quote=True)

def seg(s, a, b, start=0):
    i = s.index(a, start); j = s.index(b, i + len(a)); return i, j
def replace_between(s, a, b, new, keep_b=True):
    i, j = seg(s, a, b); return s[:i] + new + (s[j:] if keep_b else s[j + len(b):])
def must(s, old, new, n=1):
    if s.count(old) != n: raise SystemExit(f'anchor x{s.count(old)} (want {n}): {old[:70]!r}')
    return s.replace(old, new)

# ---------- 章节 ----------
def chapter(i, ch):
    cid = ch['id']; xu = cid == 'xu'
    h = f'<section class="ch band" id="{cid}"><div class="wrap chg">\n  <div class="txt">\n'
    h += f'    <h2><span>{"序" if xu else "第" + CN[i] + "章"}</span>{ch["title"]}</h2>\n'
    if ch.get('quote'): h += f'    <div class="quote"><q>{ch["quote"][0]}</q><div>{ch["quote"][1]}</div></div>\n'
    h += '    <p class="src">读原文：' + ''.join(f'<a href="{esc(u)}" target="_blank" rel="noopener">{l}</a>' for u, l in ch['src']) + '</p>\n'
    h += '    ' + ch['body'] + '\n'
    h += '    <div class="box keys"><h4>记住三句</h4><ol>' + ''.join(f'<li>{k}</li>' for k in ch['keys']) + '</ol></div>\n'
    if ch.get('do'): h += f'    <div class="box do"><h4>今天的练习</h4>{ch["do"]}</div>\n'
    if not xu: h += f'    <div class="vf" id="v-{cid}" data-ch="{cid}"></div>\n    <div class="coach" id="co-{cid}" data-ch="{cid}"></div>\n    <div class="qabox" id="ask-{cid}" data-ch="{cid}"></div>\n'
    h += f'    <button class="btn done" data-ch="{cid}" aria-pressed="false">本章学完</button>\n  </div>\n'
    h += f'  <div class="side"><div class="tool">{ch["side"]}</div></div>\n</div></section>\n'
    return h

CSS = '''<style>
.who{display:grid;gap:10px 24px;grid-template-columns:repeat(auto-fit,minmax(min(100%,13em),1fr));margin:0 0 18px;padding:16px 18px;border:1px solid var(--line);border-radius:12px;background:var(--soft);max-width:38em}
.who div span{display:block;font-size:13px;color:var(--mute)}
.who div b{font-size:16px}
.ckl{display:grid;gap:2px;margin:6px 0 10px}
.ckl label{display:grid;grid-template-columns:26px minmax(0,1fr);gap:8px;align-items:start;padding:7px 0;border-bottom:1px solid var(--line);cursor:pointer;font-size:15px}
.ckl input{width:20px;height:20px;margin:2px 0 0;accent-color:var(--red)}
.tout{margin:12px 0 0}
.seg{display:flex;flex-wrap:wrap;gap:6px;margin:4px 0 10px}
.seg button{min-height:40px;padding:6px 12px;border:1px solid var(--line);border-radius:20px;background:var(--bg);color:var(--ink);cursor:pointer;font-size:15px}
.seg button[aria-pressed=true]{background:var(--ink);color:var(--bg);border-color:var(--ink)}
.lxbig{display:flex;flex-wrap:wrap;gap:8px}
.lxbig span{color:#fff;font-weight:700;font-size:20px;padding:6px 14px;border-radius:10px}
.lxsc{margin-top:10px;padding-top:8px;border-top:1px solid var(--line)}
.lxsc ul{list-style:none;padding:0;margin:4px 0 0;font-size:14px}
.lxsc li{padding:2px 0}.lxsc li.no,.lxsc li.na{color:var(--mute)}
#lxstripfig{min-height:310px}
#lxstrip,#lxcase svg{width:100%;display:block}
.sq{margin:14px 0 6px;font-size:15px;font-weight:600}
</style>
'''

def build():
    s = T
    # head
    s = must(s, '<title>养家心法学习</title>', f'<title>{TITLE}学习</title>')
    s = re.sub(r'<meta name="claude:search" content="[^"]*">', '<meta name="claude:search" content="' + esc(
        '按 GitHub 开源项目 trading-mastery 里的《龙行刺情绪周期交易体系》改写的网页学习版：序言加十章，讲中级与短线双情绪周期、指数气氛与题材级别、八种龙头、十种买入手法、格局与切换、卖点、仓位与空仓纪律、复盘与心态。行情数据每个交易日自动抓取，页首每天给出双周期机器初判；每章有工具、跟踪大盘预测、和 Claude 对练、问 Claude，附自测题。') + '">', s, count=1)
    # header
    s = replace_between(s, '<header class="top band">', '</header>', f'''<header class="top band">
  <div class="wrap">
    <div>
      <h1>{TITLE} 网页学习版</h1>
      <p>两套情绪周期给市场定位：中级定方向和仓位，短线定今天的动作；落在最危险的组合里，就空仓。</p>
    </div>
    <div class="prog" aria-live="polite">已学完 <b id="pnum">0</b> / 11 章<div class="bar"><i id="pbar"></i></div></div>
  </div>
''')
    nav = '<a href="../../" id="shelf" hidden>‹ 书架</a><a href="#track">验证</a><a href="#xu">序</a>' + ''.join(
        f'<a href="#{c["id"]}">{CN[i]} {c["nav"]}</a>' for i, c in enumerate(C.CHAPTERS) if c['id'] != 'xu') + \
        '<a href="#mistakes">误区</a><a href="#practice">复盘</a><a href="#quiz">自测</a><a href="#reading">原文</a>'
    s = replace_between(s, '<nav class="nav" aria-label="章节"><div class="wrap" id="navrow">', '</div></nav>',
                        '<nav class="nav" aria-label="章节"><div class="wrap" id="navrow">\n  ' + nav + '\n')
    # hero
    s = replace_between(s, '<section class="band" style="padding-top:22px" aria-label="情绪周期">', '</section>', '''<section class="band" style="padding-top:22px" aria-label="双周期定位">
  <div class="wrap hero">
    <div>
      <div class="fig" id="lxstripfig"><svg id="lxstrip" role="img" aria-label="最近交易日的涨停、跌停、最高板和中级、短线周期初判"></svg></div>
      <div class="kinfo" id="ki-lxhero"></div>
      <p class="small" style="margin:6px 0 0">每列一个交易日：红柱涨停、绿柱跌停、黑线和数字是最高板；下面两行是中级、短线的机器初判，粗框是“双重叠加”的空仓日，格子角上的小黑点表示 Claude 晚上复盘的判断和机器不同。数据每个交易日 15:05 起自动更新，点某一天看理由。</p>
    </div>
    <div class="card" id="lxcard" aria-live="polite"></div>
  </div>
''')
    s = must(s, '<li>每个交易日晚上，这里会更新当天收盘的大盘数据和 Claude 的情绪判断。</li>',
             '<li>每个交易日 15:05 起自动更新收盘数据（涨停、跌停、连板梯队、指数），页首给出双周期机器初判；Claude 的情绪判断晚上补上。</li>')
    # chapters (keep the style blocks that sat between 养家 chapters)
    i, j = seg(s, '<section class="ch band" id="xu">', '<section class="ch band" id="mistakes">')
    styles = ''.join(re.findall(r'<style>.*?</style>\n?', s[i:j], flags=re.S))
    s = s[:i] + styles + CSS + ''.join(chapter(k, c) for k, c in enumerate(C.CHAPTERS)) + '\n' + s[j:]
    s = must(s, '常见误区，和养家的解法', '常见误区，和龙行刺的解法')
    # practice
    a = s.index('<section class="ch band" id="practice">'); b = s.index('</div></section>', a) + len('</div></section>')
    s = s[:a] + '''<section class="ch band" id="practice"><div class="wrap chg">
  <div>
    <h2 style="font-size:clamp(28px,3.6vw,40px);margin-bottom:12px">每日复盘：原文十四项</h2>
    <p class="small" style="margin:0 0 14px">最高板、次高板、梯队、情绪指标和机器初判的周期已按最新收盘自动填好；补上主线、龙头和计划再保存，电脑和手机会同步。</p>
    <form id="rvform" class="tool">
      <div class="grid2">
        <label class="f">日期<input type="date" id="rv-d"></label>
        <label class="f">中级周期<select id="rv-mid"></select></label>
        <label class="f">短线周期<select id="rv-short"></select></label>
        <label class="f">最高板<input type="text" id="rv-lb" maxlength="60"></label>
        <label class="f">次高板<input type="text" id="rv-lb2" maxlength="80"></label>
        <label class="f">空间梯队<input type="text" id="rv-lad" maxlength="80"></label>
        <label class="f">主线<input type="text" id="rv-main" maxlength="30" placeholder="例：大消费/旅游"></label>
        <label class="f">主线龙头<input type="text" id="rv-lead" list="rv-dl" maxlength="20"></label>
        <label class="f">分支<input type="text" id="rv-br" maxlength="30"></label>
        <label class="f">分支龙头<input type="text" id="rv-brl" list="rv-dl" maxlength="20"></label>
        <label class="f">持有个股<input type="text" id="rv-hold" maxlength="60"></label>
      </div><datalist id="rv-dl"></datalist>
      <label class="f" style="margin:12px 0">情绪指标<input type="text" id="rv-emo" maxlength="120"></label>
      <label class="f" style="margin-bottom:12px">市场表现<input type="text" id="rv-mkt" maxlength="160"></label>
      <label class="f" style="margin-bottom:12px">明日预期<input type="text" id="rv-exp" maxlength="160"></label>
      <label class="f" style="margin-bottom:12px">交易计划（手法、仓位、看错在哪出局）<input type="text" id="rv-plan" maxlength="200"></label>
      <div style="display:flex;flex-wrap:wrap;gap:8px"><button class="btn pri" type="submit">保存这份复盘</button><button class="btn" type="button" id="rv-fill">重新填入最新数据</button><button class="btn" type="button" id="rv-copy">复制为文字</button></div>
      <p class="small" id="rv-msg" style="margin:8px 0 0" aria-live="polite"></p>
    </form>
    <h3 style="font-size:21px;margin:26px 0 8px">复盘记录</h3>
    <div class="scroll"><table class="stack" id="logtable"><thead><tr><th>日期</th><th>周期</th><th>最高板</th><th>主线 / 龙头</th><th>交易计划</th><th></th></tr></thead><tbody id="logbody"></tbody></table></div>
    <p class="small" id="samplenote" hidden>上面一条是示例，记下第一份复盘后可以删掉。<button class="btn sm" id="delsample" type="button">删除示例</button></p>
  </div>
  <div class="side"><div class="tool">
    <h3>收盘后复盘清单</h3>
    <div id="cklist"></div>
    <p class="small" id="ckcount" style="margin:10px 0 0"></p>
  </div></div>
</div></section>''' + s[b:]
    # reading + footer
    a = s.index('<section class="ch band" id="reading">'); b = s.index('</div></section>', a) + len('</div></section>')
    links = ''.join(f'<li><a href="{esc(u)}" target="_blank" rel="noopener"><b>{esc(t)}</b><span>{esc(d)}</span></a></li>' for t, u, d in C.READING)
    s = s[:a] + f'''<section class="ch band" id="reading"><div class="wrap">
  <h2 style="font-size:clamp(28px,3.6vw,40px);margin-bottom:8px">原文与说明</h2>
  <p class="small" style="margin:0 0 18px;max-width:46em">{C.READING_NOTE}</p>
  <ul class="links">{links}</ul>
</div></section>''' + s[b:]
    s = re.sub(r'<footer class="band" style="padding-block:24px"><div class="wrap small">.*?</div></footer>',
               '<footer class="band" style="padding-block:24px"><div class="wrap small">学习资料：内容是对开源项目 trading-mastery 中《龙行刺情绪周期交易体系》的转述和整理，原话只摘最短的一句并注明出处；行情数据来自东方财富、腾讯财经公开接口，机器初判只用于练习，不构成投资建议。股市有风险，先模拟、后实盘。</div></footer>', s, count=1, flags=re.S)

    # ---------- script ----------
    a = s.index('<script>'); b = s.rindex('</script>'); js = s[a:b]
    js = replace_between(js, 'function clean(v){', '\nfunction mkts(){', '''function clean(v){
 if(!v||typeof v!=='object'||typeof v.date!=='string'||!/^\\d{4}-\\d{2}-\\d{2}$/.test(v.date)) return null;
 const num=x=>{if(x===''||x==null) return null; const n=Number(x); return Number.isFinite(n)?n:null};
 const arr=x=>Array.isArray(x)?x.filter(s=>typeof s==='string').map(s=>s.replace(/\\s+/g,'')).filter(Boolean).slice(0,800):[];
 const str=(x,n)=>typeof x==='string'?x.slice(0,n):'';
 const top=Array.isArray(v.top)?v.top.filter(t=>Array.isArray(t)&&t.length>=3).map(t=>[String(t[0]),String(t[1]).replace(/\\s+/g,''),+t[2]||0,+t[3]||0]).slice(0,40):[];
 return {date:v.date,sh:num(v.sh),amt:num(v.amt),zt:num(v.zt),dt:num(v.dt),zbr:num(v.zbr),lb:num(v.lb),lbNames:arr(v.lbNames),prem:num(v.prem),ztList:arr(v.ztList),stage:str(v.stage,8),note:str(v.note,300),theme:str(v.theme,40),
  lb2:num(v.lb2),lb2Names:arr(v.lb2Names),lbn:num(v.lbn),l1:num(v.l1),l2:num(v.l2),l3:num(v.l3),l4:num(v.l4),zb:num(v.zb),up:num(v.up),down:num(v.down),cyb:num(v.cyb),zz1000:num(v.zz1000),sz:num(v.sz),top,lxMid:str(v.lxMid,4),lxShort:str(v.lxShort,4),lxNote:str(v.lxNote,200)};
}''')
    js = replace_between(js, '/* hero wave */', '/* mistakes */', LXJS + '\n\n')
    js = re.sub(r'const MS=\[.*?\];\n', 'const MS=' + json.dumps([list(m) for m in C.MISTAKES], ensure_ascii=False) + ';\n', js, count=1, flags=re.S)
    js = replace_between(js, '/* log */', '/* checklist */', '')
    js = re.sub(r'const CK=\[.*?\];\n', 'const CK=' + json.dumps(C.CK, ensure_ascii=False) + ';\n', js, count=1, flags=re.S)
    qz = ',\n'.join(' ' + json.dumps(q, ensure_ascii=False) for q in sorted(C.QUIZ, key=lambda q: (['xu'] + [f'c{k}' for k in range(1, 11)] + ['mix']).index(q['ch'])))
    js = replace_between(js, 'const QZ=[\n', '\n];', 'const QZ=[\n' + qz)
    js = re.sub(r'const QZ_VER=\d+;.*?\n', "const QZ_VER=1; {const v=LS.get('lx_quiz_ver',0); if(v!==QZ_VER){if(!LS.get('lx_qcur',null)) LS.set('lx_quiz',{}); LS.set('lx_quiz_ver',QZ_VER)}}\n", js, count=1)
    js = js.replace('第一轮是上面 85 道基础题', f'第一轮是上面 {len(C.QUIZ)} 道基础题')
    js = replace_between(js, '/* split chart */', '/* nav highlight */', '')
    js = replace_between(js, '/* K-line cases', '/* tracking:', '')
    js = replace_between(js, 'const QV={', '\nconst draftName', C.QV_JS)
    js = must(js, "const BOOK={id:'yangjia',title:'养家心法'};", f"const BOOK={{id:'{BOOK_ID}',title:'{TITLE}'}};")
    js = re.sub(r"const SUPQ=`.*?`;\n", '''const LXCOLS='date,zt,dt,zb,zbr,lb,lb_names,lb2,lb2_names,lbn,l1,l2,l3,l4,top,prem,up,down,sh,sz,cyb,zz1000,amt,stage,theme,note,zt_list,lx_mid,lx_short,lx_note';
const SUPQ=`(select 'm' as k, date::text as date, to_jsonb(x) as data from (select ${LXCOLS} from public.lxc_daily order by date desc limit 60) x) union all (select 'i' as k, date::text as date, data from (select date, data from public.market_index order by date desc limit 40) y) union all (select 'p' as k, id as date, data from public.study_progress where id = '${BOOK.id}:web')`;
''', js, count=1, flags=re.S)
    js = re.sub(r"const CLAUDE_URL='[^']*';", f"const CLAUDE_URL='{CLAUDE_URL}';", js, count=1)
    js = re.sub(r'function applyRows\(rows\)\{.*?\n', '''function lxMap(d){if(!d||typeof d!=='object') return null; const o={...d}; if('lb_names' in o){o.lbNames=o.lb_names; delete o.lb_names} if('lb2_names' in o){o.lb2Names=o.lb2_names; delete o.lb2_names} if('zt_list' in o){o.ztList=o.zt_list; delete o.zt_list} [['lx_mid','lxMid'],['lx_short','lxShort'],['lx_note','lxNote']].forEach(([a,b])=>{if(a in o){o[b]=o[a]; delete o[a]}}); if(typeof o.date==='string') o.date=o.date.slice(0,10); return o}
function applyRows(rows){const o={}, ix={}; rows.forEach(x=>{if(!x) return; if(x.k==='p'){handleWeb(x.data); return} if(x.k==='i'){const d=x.data; if(d&&typeof d==='object') ix[String(x.date).slice(0,10)]={sh:d.sh,cyb:d.cyb,zz1000:d.zz1000}; return} const d=lxMap(x.k==='m'?x.data:x); if(d&&d.date) o[d.date]=d}); if(Object.keys(o).length){msup=o; LS.set('lx_mktsup',o)} if(Object.keys(ix).length){lxIdx=ix; LS.set('lx_idx',ix)}}
''', js, count=1)
    js = re.sub(r'async function loadRest\(\)\{.*?\n syncProgress\(\);\n\}\n', '''async function loadRest(){
 try{supNote='正在刷新…'; setStamp();
  const [r,ri]=await Promise.all([fetch(`${SB_URL}/rest/v1/lxc_daily?select=${LXCOLS}&order=date.desc&limit=60`,{headers:{apikey:SB_KEY}}),fetch(`${SB_URL}/rest/v1/market_index?select=date,data&order=date.desc&limit=40`,{headers:{apikey:SB_KEY}}).catch(()=>null)]);
  if(!r.ok) throw new Error(String(r.status)); const rows=await r.json(); if(!Array.isArray(rows)) throw new Error('bad');
  let irows=[]; try{if(ri&&ri.ok) irows=(await ri.json()).map(x=>({k:'i',date:x.date,data:x.data}))}catch(e){}
  applyRows([...rows.map(x=>({...x,k:'m',data:x})),...irows]); supNote=''; renderMarket();
 }catch(e){supNote='大盘数据读取失败，先显示本机缓存'; setStamp()}
 try{const r=await fetch(`${SB_URL}/rest/v1/study_progress?select=data&id=eq.${BOOK.id}:web`,{headers:{apikey:SB_KEY}}); if(r.ok){const a=await r.json(); handleWeb(Array.isArray(a)&&a[0]?a[0].data:null)}}catch(e){}
 syncProgress();
}
''', js, count=1, flags=re.S)
    js = replace_between(js, 'function renderStrip(){', '\nfunction autoThermo(){', '''function renderStrip(){
 const list=mkts(), m=list[list.length-1], p=list[list.length-2]; setStamp();
 if(!m){$('#tkfigs').innerHTML='<div><span>大盘数据</span><b>等待更新</b></div>'; $('#tkjudge').hidden=true; return}
 const cmp=(a,b)=>(a==null||b==null)?'':`<i>比前日 ${a-b>0?'+':''}${a-b}</i>`, cls=x=>x>0?'up':x<0?'dn':'';
 const F=[['上证指数',`<b class="${cls(m.sh)}">${fmtPct(m.sh)}</b>`],['创业板指',`<b class="${cls(m.cyb)}">${fmtPct(m.cyb)}</b>`],['涨停',`<b>${nz(m.zt)}</b>${cmp(m.zt,p?.zt)}`],['跌停',`<b>${nz(m.dt)}</b>${cmp(m.dt,p?.dt)}`],['炸板率',`<b>${m.zbr!=null?m.zbr.toFixed(1)+'%':'—'}</b>`],['最高板',`<b>${nz(m.lb)} 板</b><i>${esc(m.lbNames.join('、'))}</i>`],['次高板',`<b>${nz(m.lb2)} 板</b><i>${esc((m.lb2Names||[]).slice(0,2).join('、'))}${(m.lb2Names||[]).length>2?'等':''}</i>`],['连板家数',`<b>${nz(m.lbn)}</b>${cmp(m.lbn,p?.lbn)}`],['昨日涨停今日',`<b class="${cls(m.prem)}">${fmtPct(m.prem)}</b>`]];
 if(m.up!=null) F.push(['上涨 / 下跌',`<b>${m.up}</b><i>/ ${m.down}</i>`]); if(m.amt!=null) F.push(['两市成交',`<b>${(m.amt/10000).toFixed(2)} 万亿</b>`]);
 $('#tkfigs').innerHTML=F.map(f=>`<div><span>${f[0]}</span>${f[1]}</div>`).join('');
 lxCompute(); const c=lxLast(), j=$('#tkjudge');
 let h=c?`机器初判：中级 <b style="color:${lxMidCol(c.mid)}">${c.mid||'—'}</b> · 短线 <b style="color:${lxShortCol(c.short)}">${c.short||'—'}</b>${c.dbl?'　<b>双重叠加：空仓日</b>':''}`:'';
 if(m.lxMid||m.lxShort) h+=`<br>Claude 的双周期判断：中级 <b style="color:${lxMidCol(m.lxMid)}">${esc(m.lxMid||'—')}</b> · 短线 <b style="color:${lxShortCol(m.lxShort)}">${esc(m.lxShort||'—')}</b>${m.lxNote?`<br><span class="small">${esc(m.lxNote)}</span>`:''}`;
 if(m.stage||m.note) h+=`<br>Claude 的情绪判断（养家六阶段）：<b>${esc(m.stage||'—')}</b>${m.theme?`　主线：${esc(m.theme)}`:''}${m.note?`<br><span class="small">${esc(m.note)}</span>`:''}`;
 else h+=`<br><span class="small">Claude 对当天情绪的文字判断，晚上复盘后补上。</span>`;
 j.hidden=false; j.style.borderLeftColor=c?lxMidCol(c.mid):'var(--ink)'; j.innerHTML=h;
}''')
    js = replace_between(js, 'function autoThermo(){', '\nfunction renderMarket(){', 'function autoThermo(){}')
    js = re.sub(r'function renderMarket\(\)\{[^\n]*\}', 'function renderMarket(){renderStrip(); renderAllV(); lxRefresh()}', js, count=1)
    i, j2 = seg(js, "$('#tfill').addEventListener('click',()=>{", '\n});\n'); js = js[:i] + js[j2 + len('\n});\n'):]
    js = re.sub(r'function mktText\(\)\{.*?\n', '''function mktText(){const a=mkts().filter(m=>m.zt!=null); if(!a.length) return '暂无'; lxCompute();
 const line=m=>{const c=lxCyc.find(x=>x.date===m.date); return `${m.date}：上证${fmtPct(m.sh)}，创业板${fmtPct(m.cyb)}，涨停${nz(m.zt)}家，跌停${nz(m.dt)}家，炸板率${m.zbr==null?'—':m.zbr+'%'}，最高板${nz(m.lb)}板（${(m.lbNames||[]).join('、')}），次高板${nz(m.lb2)}板（${(m.lb2Names||[]).slice(0,4).join('、')}），连板${nz(m.lbn)}家（2板${nz(m.l2)}、3板${nz(m.l3)}、4板以上${nz(m.l4)}），昨日涨停股今日${fmtPct(m.prem)}${m.up!=null?`，涨跌家数${m.up}/${m.down}`:''}；机器初判：中级${c&&c.mid||'—'}、短线${c&&c.short||'—'}${c&&c.dbl?'（双重叠加）':''}${m.lxMid?`；Claude 晚上复盘的判断：中级${m.lxMid}、短线${m.lxShort||'—'}（${m.lxNote||''}）`:''}。`};
''', js, count=1)
    js = js.replace('《养家心法》', '《${BOOK.title}》').replace('（含真实K线案例）', '（含真实行情案例）')
    js = replace_between(js, '/* 顶部问答 + 板块三问 */', '/* 手机：目录浮层', '')
    i = js.index('/* boot */')
    js = js[:i] + '''/* boot */
renderStrip(); renderAllV();
lxInitTools(); renderLog(); relabel(); renderCk(); renderQuiz(); renderDone(); lxRefresh();
if(STANDALONE){const sh=$('#shelf'); if(sh) sh.hidden=false}
initDb(); loadSup(false); renderAllCoach(); getSample().then(renderAllCoach);
renderAllAsk(); getSample().then(renderAllAsk);
if(STANDALONE) rFetch(); else {renderRelayHost(); if(LS.get('lx_relay_host',false)) relaySet(true)}
setTimeout(qzPull,1500); setInterval(()=>{if(!document.hidden) qzPull()},60000); document.addEventListener('visibilitychange',()=>{if(!document.hidden) qzPull()});
const logObs=new MutationObserver(relabel); logObs.observe($('#logbody'),{childList:true});
const roStrip=new ResizeObserver(()=>lxDrawAll()); roStrip.observe($('#lxstripfig')); roStrip.observe($('#lxcase'));
}
'''
    js = js.replace('yj_', 'lx_')
    s = s[:a] + js + s[b:]
    for bad in ['yj_', "'yangjia'", 'Jfpe8zfEa3EkqN4tK8FNMm']:
        if bad in s: raise SystemExit(f'leftover {bad!r}')
    out = ROOT / 'site/books' / BOOK_ID
    out.mkdir(parents=True, exist_ok=True)
    (out / 'index.html').write_text(s, encoding='utf-8')
    meta = {'id': BOOK_ID, 'title': TITLE, 'source': 'trading-mastery 开源项目《龙行刺情绪周期交易体系》', 'chapters': [{'id': c['id'], 'title': c['title']} for c in C.CHAPTERS]}
    (out / 'book.json').write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding='utf-8')
    bj = ROOT / 'site/books.json'; books = json.loads(bj.read_text(encoding='utf-8'))
    entry = {'id': BOOK_ID, 'title': TITLE, 'subtitle': '中级周期定方向和仓位，短线周期定当天动作：八种龙、十种手法、卖点和空仓纪律（GitHub 开源项目 trading-mastery 整理，序＋十章；行情自动抓取，每天给出双周期初判）',
             'path': f'books/{BOOK_ID}/', 'chapters': [c['id'] for c in C.CHAPTERS], 'added': '2026-12-13'}
    if CLAUDE_URL: entry['claude'] = CLAUDE_URL
    books = [x for x in books if x['id'] != BOOK_ID]
    k = next(n for n, x in enumerate(books) if x['id'] == 'yangjia') + 1
    books.insert(k, entry)
    bj.write_text(json.dumps(books, ensure_ascii=False, indent=2), encoding='utf-8')
    print('ok', len(s), 'bytes;', len(C.QUIZ), 'base questions; shelf position', k + 1)

build()
