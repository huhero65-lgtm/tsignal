"""学习站通用书页生成器：python3 tools/bookgen.py <book_id>

内容写在 tools/books/<book_id>.py（一个 BOOK 字典），生成 site/books/<book_id>/index.html 和 book.json。
样式沿用养家那本（tools/book.css 是从养家页面抽出来的全部样式）。
"""
import importlib.util, json, html, sys, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
CN = '一二三四五六七八九十'


def cnum(i):
    if i <= 10:
        return CN[i - 1]
    if i < 20:
        return '十' + CN[i - 11]
    return str(i)


def esc(s):
    return html.escape(str(s), quote=True)


def chapter_html(ch, i, book):
    cid = ch['id']
    head = '序' if cid == 'xu' else f'第{cnum(i)}章'
    src = ''
    if ch.get('src'):
        src = '<p class="src">' + esc(ch.get('src_label', '出处')) + '：' + ''.join(
            f'<a href="{esc(u)}" target="_blank" rel="noopener">{esc(t)}</a>' if u else f'<span>{esc(t)}</span>'
            for t, u in ch['src']) + '</p>'
    quote = ''
    if ch.get('quote'):
        q, note = ch['quote']
        quote = f'<div class="quote"><b>{q}</b><div>{note}</div></div>'
    keys = ''
    if ch.get('keys'):
        keys = '<div class="box keys"><h4>记住三句</h4><ol>' + ''.join(f'<li>{k}</li>' for k in ch['keys']) + '</ol></div>'
    do = f'<div class="box do"><h4>今天的练习</h4>{ch["do"]}</div>' if ch.get('do') else ''
    side = ch.get('side', '')
    side_html = f'<div class="side"><div class="tool">{side}</div></div>' if side else '<div class="side"></div>'
    return f'''<section class="ch band" id="{cid}"><div class="wrap chg">
  <div class="txt">
    <h2><span>{head}</span>{ch["title"]}</h2>
    {quote}
    {src}
    {ch["body"]}
    {keys}
    {do}
    <button class="btn done" data-ch="{cid}" aria-pressed="false">{'序读完' if cid == 'xu' else '本章学完'}</button>
  </div>
  {side_html}
</div></section>
'''


def build(book_id):
    spec = importlib.util.spec_from_file_location('b', ROOT / 'tools' / 'books' / f'{book_id}.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    B = m.BOOK
    css = (ROOT / 'tools' / 'book.css').read_text(encoding='utf-8')
    chs = B['chapters']
    ids = [c['id'] for c in chs]
    n_real = len([c for c in chs if c['id'] != 'xu'])
    nav = '<a href="../../" id="shelf">‹ 书架</a>' + ''.join(
        f'<a href="#{c["id"]}">{"序" if c["id"] == "xu" else cnum(i) + " " + c["nav"]}</a>'
        for i, c in enumerate(chs)) + '<a href="#mistakes">误区</a><a href="#quiz">自测</a><a href="#reading">出处</a>'
    body = ''.join(chapter_html(c, i, B) for i, c in enumerate(chs))
    ms_rows = ''.join(f'<tr><td data-l="误区">{a}</td><td data-l="正解">{b}</td><td data-l="回看"><a href="#{c}">{esc(d)}</a></td></tr>'
                      for a, b, c, d in B['mistakes'])
    chnames = {c['id']: ('序' if c['id'] == 'xu' else f'第{cnum(i)}章 ' + c['title']) for i, c in enumerate(chs)}
    quiz = [dict(q) for q in B['quiz']]
    for q in quiz:
        assert q['ch'] in chnames or q['ch'] == 'mix', q
        assert 0 <= q['a'] < len(q['o']), q
    order = ids + ['mix']
    quiz.sort(key=lambda q: order.index(q['ch']))
    reading = ''.join(f'<li><a href="{esc(u)}" target="_blank" rel="noopener"><b>{esc(t)}</b><span>{esc(d)}</span></a></li>' if u else
                      f'<li><div class="nolink"><b>{esc(t)}</b><span>{esc(d)}</span></div></li>' for t, u, d in B['reading'])
    tools_js = B.get('js', '')
    page = f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(B["title"])}学习</title>
<meta name="claude:search" content="{esc(B["search"])}">
<link rel="manifest" href="/manifest.webmanifest" crossorigin="use-credentials">
<link rel="icon" href="/icon-192.png" type="image/png">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<meta name="theme-color" content="#c3161d">
<meta name="apple-mobile-web-app-title" content="学习站">
<style>
{css}
.nolink{{display:block;height:100%;border:1px dashed var(--line);border-radius:10px;padding:14px 16px}}
.nolink b{{display:block;color:var(--ink)}}.nolink span{{font-size:14px;color:var(--mute)}}
.who{{display:grid;gap:10px 24px;grid-template-columns:repeat(auto-fit,minmax(min(100%,13em),1fr));margin:0 0 18px;padding:16px 18px;border:1px solid var(--line);border-radius:12px;background:var(--soft)}}
.who div span{{display:block;font-size:13px;color:var(--mute)}}
.who div b{{font-size:16px}}
.ckl{{display:grid;gap:2px;margin:6px 0 10px}}
.ckl label{{display:grid;grid-template-columns:26px minmax(0,1fr);gap:8px;align-items:start;padding:7px 0;border-bottom:1px solid var(--line);cursor:pointer;font-size:15px}}
.ckl input{{width:20px;height:20px;margin:2px 0 0;accent-color:var(--red)}}
.tout{{margin:12px 0 0}}
.tool .seg{{display:flex;flex-wrap:wrap;gap:6px;margin:4px 0 10px}}
.tool .seg button{{min-height:40px;padding:6px 12px;border:1px solid var(--line);border-radius:20px;background:var(--bg);color:var(--ink);cursor:pointer;font-size:14px}}
.tool .seg button[aria-pressed=true]{{background:var(--ink);color:var(--bg);border-color:var(--ink)}}
.logl{{list-style:none;padding:0;margin:10px 0 0;font-size:14px}}
.logl li{{padding:8px 0;border-bottom:1px solid var(--line)}}
.logl li small{{color:var(--mute);margin-right:8px}}
</style>
</head>
<body>
<header class="top band">
  <div class="wrap">
    <div>
      <h1>{esc(B["title"])} 网页学习版</h1>
      <p>{B["tagline"]}</p>
    </div>
    <div class="prog" aria-live="polite">已学完 <b id="pnum">0</b> / {len(ids)} 章<div class="bar"><i id="pbar"></i></div></div>
  </div>
</header>
<nav class="nav" aria-label="章节"><div class="wrap" id="navrow">{nav}</div></nav>
{body}
<section class="ch band" id="mistakes"><div class="wrap">
  <h2 style="font-size:clamp(28px,3.6vw,40px);margin-bottom:18px">常见误区，和{esc(B["short"])}的解法</h2>
  <div class="scroll"><table class="stack"><thead><tr><th>误区</th><th>正解</th><th>回看</th></tr></thead><tbody>{ms_rows}</tbody></table></div>
</div></section>
<section class="ch band" id="quiz"><div class="wrap">
  <div class="qhead">
    <h2 style="font-size:clamp(28px,3.6vw,40px)">自测：{len(quiz)} 道题检验学得怎么样</h2>
    <div style="display:flex;flex-wrap:wrap;align-items:center;gap:10px 14px"><span class="qf" role="group" aria-label="筛选"><button class="btn sm" type="button" data-qf="all">全部</button><button class="btn sm" type="button" data-qf="todo">未答</button><button class="btn sm" type="button" data-qf="wrong">答错</button></span><b id="qscore" aria-live="polite"></b><button class="btn sm" type="button" id="qreset">重做</button></div>
  </div>
  <div class="qgrid" id="qgrid"></div>
</div></section>
<section class="ch band" id="reading"><div class="wrap">
  <h2 style="font-size:clamp(28px,3.6vw,40px);margin-bottom:10px">出处与说明</h2>
  <p style="max-width:46em">{B["reading_note"]}</p>
  <ul class="links">{reading}</ul>
</div></section>
<footer class="band"><div class="wrap small">{B["footer"]} 学习用途，不构成投资建议。<span id="syncnote"></span></div></footer>
<script>
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));
const LS={{get(k,d){{try{{const v=localStorage.getItem(k);return v==null?d:JSON.parse(v)}}catch(e){{return d}}}},set(k,v){{try{{localStorage.setItem(k,JSON.stringify(v))}}catch(e){{}}}}}};
const BOOK={json.dumps({'id': B['id'], 'title': B['title']}, ensure_ascii=False)};
const CHS={json.dumps(ids)}, CHT={json.dumps(chnames, ensure_ascii=False)};
const P=k=>BOOK.id+'_'+k;
let done=LS.get(P('done'),{{}}); if(!done||typeof done!=='object') done={{}};
function renderDone(){{
 $$('.done').forEach(b=>{{const on=!!done[b.dataset.ch]; b.setAttribute('aria-pressed',String(on)); b.textContent=on?'已学完 ✓':(b.dataset.ch==='xu'?'序读完':'本章学完')}});
 const n=CHS.filter(k=>done[k]).length; $('#pnum').textContent=n; $('#pbar').style.width=(n/CHS.length*100)+'%';
 $$('#navrow a[href^="#"]').forEach(a=>a.classList.toggle('ok',!!done[a.getAttribute('href').slice(1)]));
}}
$$('.done').forEach(b=>b.addEventListener('click',()=>{{done[b.dataset.ch]=!done[b.dataset.ch]; LS.set(P('done'),done); renderDone(); syncProgress();}}));
const navA=$$('#navrow a[href^="#"]');
const navObs=new IntersectionObserver(es=>{{es.forEach(en=>{{if(en.isIntersecting){{const id=en.target.id; navA.forEach(a=>a.classList.toggle('on',a.getAttribute('href')==='#'+id))}}}})}},{{rootMargin:'-40% 0px -55% 0px'}});
$$('section[id]').forEach(s=>navObs.observe(s));
$$('table.stack').forEach(t=>{{const hs=[...t.tHead.rows[0].cells].map(c=>c.textContent); [...t.tBodies[0].rows].forEach(r=>[...r.cells].forEach((c,i)=>{{if(!c.hasAttribute('data-l')) c.dataset.l=hs[i]||''}}))}});

/* quiz */
const QZ={json.dumps(quiz, ensure_ascii=False)};
let qa=LS.get(P('quiz'),{{}}); if(!qa||typeof qa!=='object') qa={{}};
let qfilter='all'; const qKeep=new Set();
const qzChName=c=>c==='mix'?'综合':(CHT[c]||'');
function renderQuiz(){{
 const out=[]; let last=null;
 QZ.forEach((z,i)=>{{const an=qa[i]!=null;
  if(qfilter==='todo'&&an&&!qKeep.has(i)) return; if(qfilter==='wrong'&&!(an&&qa[i]!==z.a)) return;
  if(z.ch!==last){{last=z.ch; out.push(`<h3 class="qsec">${{esc(qzChName(z.ch))}}</h3>`)}}
  out.push(`<div class="qz"><p class="qq">${{i+1}}. ${{esc(z.q)}}</p><div class="qo">${{z.o.map((o,j)=>`<button class="o2 ${{an&&j===z.a?'ok':''}} ${{an&&j===qa[i]&&j!==z.a?'no':''}}" data-q="${{i}}" data-o="${{j}}" ${{an?'disabled':''}}>${{esc(o)}}</button>`).join('')}}</div>${{an?`<p class="qe"><b style="color:${{qa[i]===z.a?'var(--green)':'var(--red)'}}">${{qa[i]===z.a?'答对了。':'再想想。'}}</b>${{esc(z.e)}}</p>`:''}}</div>`)}});
 if(!out.length) out.push(`<p class="small qsec">${{qfilter==='wrong'?'还没有答错的题。':'题都答完了。'}}</p>`);
 $('#qgrid').innerHTML=out.join('');
 const n=Object.keys(qa).length, ok=QZ.filter((z,i)=>qa[i]===z.a).length;
 $('#qscore').textContent=n?`${{ok}} / ${{QZ.length}}`:`共 ${{QZ.length}} 题`;
 $$('[data-qf]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.qf===qfilter)));
}}
$('#qgrid').addEventListener('click',e=>{{const b=e.target.closest('.o2'); if(!b||b.disabled) return; const i=+b.dataset.q; qa[i]=+b.dataset.o; qKeep.add(i); LS.set(P('quiz'),qa); renderQuiz(); syncProgress();}});
$('#qreset').addEventListener('click',()=>{{qa={{}}; qKeep.clear(); LS.set(P('quiz'),qa); renderQuiz(); syncProgress();}});
$$('[data-qf]').forEach(b=>b.addEventListener('click',()=>{{qfilter=b.dataset.qf; qKeep.clear(); renderQuiz()}}));

/* tools */
{tools_js}

/* progress sync (same table as 养家那本: study_progress, id = book:web) */
const SB_URL='https://crwltenijjuiknnrlllu.supabase.co', SB_KEY='sb_publishable_P5Lf126Sn9GYBGAkLbBSjA_DIPhbPeX';
let webLoaded=false, lastSync=LS.get(P('lastsync'),''), syncTimer=null;
function setSyncNote(t){{const el=$('#syncnote'); if(el) el.textContent=' '+t}}
function progressObj(){{return {{title:BOOK.title,chapters:CHT,done:CHS.filter(k=>done[k]),quiz:{{answered:Object.keys(qa).length,correct:QZ.filter((z,i)=>qa[i]===z.a).length,total:QZ.length}}}}}}
async function doSync(){{
 try{{if(!webLoaded) return; const o=progressObj(), body=JSON.stringify(o); if(body===lastSync) return;
  const r=await fetch(SB_URL+'/rest/v1/study_progress',{{method:'POST',headers:{{apikey:SB_KEY,'Content-Type':'application/json',Prefer:'resolution=merge-duplicates,return=minimal'}},body:JSON.stringify({{id:BOOK.id+':web',data:{{...o,book:BOOK.id,updated:new Date().toISOString(),via:'web'}},updated_at:new Date().toISOString()}})}});
  if(!r.ok) throw new Error(String(r.status)); lastSync=body; LS.set(P('lastsync'),body); setSyncNote('学习进度已同步。');
 }}catch(e){{setSyncNote('学习进度这次没同步上，下次操作时会再试。')}}
}}
function syncProgress(){{clearTimeout(syncTimer); syncTimer=setTimeout(doSync,3000)}}
(async()=>{{try{{const r=await fetch(`${{SB_URL}}/rest/v1/study_progress?select=data&id=eq.${{BOOK.id}}:web`,{{headers:{{apikey:SB_KEY}}}}); const rows=r.ok?await r.json():[];
  const d=rows&&rows[0]&&rows[0].data; let ch=false;
  if(d&&Array.isArray(d.done)) d.done.forEach(k=>{{if(CHS.includes(k)&&!done[k]){{done[k]=true; ch=true}}}});
  if(ch){{LS.set(P('done'),done); renderDone()}}
 }}catch(e){{}} webLoaded=true; syncProgress();}})();
renderDone(); renderQuiz();
</script>
</body>
</html>
'''
    out = ROOT / 'site' / 'books' / B['id']
    out.mkdir(parents=True, exist_ok=True)
    (out / 'index.html').write_text(page, encoding='utf-8')
    meta = {'id': B['id'], 'title': B['title'], 'source': B['source'],
            'chapters': [{'id': c['id'], 'title': c['title']} for c in chs]}
    (out / 'book.json').write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding='utf-8')
    # bookshelf entry
    bj = ROOT / 'site' / 'books.json'
    books = json.loads(bj.read_text(encoding='utf-8'))
    entry = {'id': B['id'], 'title': B['title'], 'subtitle': B['subtitle'], 'path': f'books/{B["id"]}/',
             'chapters': ids, 'added': B['added']}
    books = [b for b in books if b['id'] != B['id']] + [entry]
    bj.write_text(json.dumps(books, ensure_ascii=False, indent=2), encoding='utf-8')
    print(B['id'], len(page), 'bytes,', n_real, 'chapters,', len(quiz), 'questions')


if __name__ == '__main__':
    for b in sys.argv[1:]:
        build(b)
