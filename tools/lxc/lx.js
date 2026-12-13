/* ===== 龙行刺：双周期规则引擎、页首定位、各章工具、每日复盘 ===== */
const SHORTS=[
 {n:'结束',hot:0,risk:1,look:'主线龙头断板；高度压到 3 板及以下，连板降到个位',act:'2—3 板中位接力补涨；中级开启、高潮时可低吸龙头首阴',warn:'补涨股第二天被核按钮'},
 {n:'混沌',hot:1,risk:1,look:'龙头断板后题材四处开花，资金没有方向',act:'中位接力补涨；（中级开启、高潮时）龙头反包低吸；首板、二板低位试错',warn:'试错成本高、成功率低'},
 {n:'确认',hot:2,risk:0,look:'主线题材卡位成功，资金形成合力',act:'龙头接力',warn:'主线认错，站错队'},
 {n:'加速',hot:3,risk:0,look:'主线加速，出现连板跟风助攻',act:'龙头接力；龙头买不到时做龙二套利；老龙反抽',warn:'跟风股第二天溢价不够'},
 {n:'高潮',hot:4,risk:1,look:'板块全面发酵，板块内连板明显增多',act:'龙头格局（中级开启、高潮时）；留意低位板块准备切换',warn:'跟风股成了接盘重灾区'}
];
const MIDS=[
 {n:'开启',hot:2,cap:'八成到满仓',capv:[8,10],risk:0,act:'与指数共振的板；情绪加速时的空间补涨龙；核心股首阴低吸'},
 {n:'发酵',hot:1,cap:'一到三成',capv:[1,3],risk:1,act:'上一阶段题材的低位补涨（首板、二板）；新题材卡位'},
 {n:'高潮',hot:3,cap:'八成到满仓，跟风只做套利',capv:[8,10],risk:0,act:'题材龙接力，围绕核心做；有辨识度的分歧低吸、中军低吸'},
 {n:'主跌',hot:0,cap:'一成以内',capv:[0,1],risk:1,act:'空仓最好；手痒只做首板、二板的换手轮动'}
];
const lxHeat=f=>f<=0.5?`color-mix(in srgb, #8a8a92 ${Math.round(f*200)}%, var(--green))`:`color-mix(in srgb, var(--red) ${Math.round((f-0.5)*200)}%, #8a8a92)`;
const lxShortCol=n=>{const i=SHORTS.findIndex(s=>s.n===n); return i<0?'var(--soft)':lxHeat(SHORTS[i].hot/4)};
const lxMidCol=n=>{const i=MIDS.findIndex(s=>s.n===n); return i<0?'var(--soft)':lxHeat(MIDS[i].hot/3)};
let lxIdx=LS.get('lx_idx',{}); if(!lxIdx||typeof lxIdx!=='object') lxIdx={};
const fmtFbt=f=>{f=+f||0; if(!f) return ''; const s=String(f).padStart(6,'0'); return `${s.slice(0,2)}:${s.slice(2,4)}`};
const lxRound=x=>x==null?null:Math.round(x*100)/100;

/* 中级四阶段：按原文的参考数字逐条打分（null = 数据不够，不计） */
function lxMidScore(x){
 const c=(t,v,key)=>({t,v:(v===null||v===undefined||Number.isNaN(v))?null:!!v,key:!!key});
 const has=(...a)=>a.every(v=>v!=null);
 const S={
  '开启':[c('指数先跌后稳：前 5 日累计跌超 1.5%，今天跌幅不超过 0.3%',has(x.sh5,x.sh)?(x.sh5<-1.5&&x.sh>=-0.3):null),
         c('涨停≥30 家',has(x.zt)?x.zt>=30:null),
         c('打破近期空间：最高板≥6 板，且高于前 10 日最高',has(x.lb)?(x.lb>=6&&(x.pmax==null||x.lb>x.pmax)):null,true),
         c('跌停≤5 家',has(x.dt)?x.dt<=5:null)],
  '发酵':[c('指数横盘：近 5 日累计涨跌在 ±2% 以内',has(x.shw)?Math.abs(x.shw)<2:null),
         c('空间被压在 5 板及以内',has(x.lb)?x.lb<=5:null,true),
         c('连板 10—20 家',has(x.lbn)?(x.lbn>=10&&x.lbn<=20):null),
         c('跌停 5—10 家',has(x.dt)?(x.dt>=5&&x.dt<=10):null)],
  '高潮':[c('情绪和指数共振向上：上证涨超 0.5%，涨停明显多于平时'+(x.avg?`（≥20 日平均 ${Math.round(x.avg)} 家的 1.5 倍）`:'（≥100 家）'),has(x.sh,x.zt)?(x.sh>0.5&&(x.avg?x.zt>=1.5*x.avg:x.zt>=100)):null,true),
         c('空间≥8 板',has(x.lb)?x.lb>=8:null),
         c('连板≥30 家',has(x.lbn)?x.lbn>=30:null)],
  '主跌':[c('情绪和指数共振下杀：上证跌 0.5% 以上且跌停≥15 家',has(x.sh,x.dt)?(x.sh<=-0.5&&x.dt>=15):null),
         c('空间被压在 4 板及以内',has(x.lb)?x.lb<=4:null),
         c('连板≤10 家',has(x.lbn)?x.lbn<=10:null),
         c('跌停≥15 家',has(x.dt)?x.dt>=15:null,true)]
 };
 const out={};
 for(const [k,arr] of Object.entries(S)){const kn=arr.filter(z=>z.v!==null), met=kn.filter(z=>z.v).length; out[k]={conds:arr,met,known:kn.length,s:kn.length?met/kn.length:0,key:arr.find(z=>z.key).v===true}}
 return out;
}
/* 逐日给出中级、短线初判。list：按日期升序、带涨停数据的交易日 */
function lxCycles(list){
 const days=[...new Set([...Object.keys(lxIdx),...list.map(m=>m.date)])].sort();
 const shOf=d=>{const r=list.find(m=>m.date===d); const v=r&&r.sh!=null?r.sh:(lxIdx[d]&&lxIdx[d].sh); return v==null?null:+v};
 const res=[]; let pm=null, ps=null;
 list.forEach((m,i)=>{
  const di=days.indexOf(m.date), pd=days.slice(Math.max(0,di-5),di), wd=days.slice(Math.max(0,di-4),di+1);
  const sum=a=>{const v=a.map(shOf).filter(x=>x!=null); return v.length>=3?lxRound(v.reduce((s,x)=>s+x,0)):null};
  const back=list.slice(Math.max(0,i-20),i), zts=back.map(x=>x.zt).filter(x=>x!=null), lbs=list.slice(Math.max(0,i-10),i).map(x=>x.lb).filter(x=>x!=null);
  const x={sh:m.sh,sh5:sum(pd),shw:sum(wd),zt:m.zt,dt:m.dt,lb:m.lb,lbn:m.lbn,avg:zts.length>=5?zts.reduce((a,b)=>a+b,0)/zts.length:null,pmax:lbs.length?Math.max(...lbs):null};
  const sc=lxMidScore(x);
  let cand=Object.keys(sc).filter(k=>sc[k].key).sort((a,b)=>sc[b].s-sc[a].s)[0]||null, mid=pm, mwhy='';
  if(!pm){mid=cand||Object.keys(sc).sort((a,b)=>sc[b].s-sc[a].s)[0]; mwhy=`第一天按最吻合的阶段起算（${mid} ${sc[mid].met}/${sc[mid].known}）`}
  else if(cand&&cand!==pm&&sc[cand].s>=0.66&&sc[cand].s>sc[pm].s){mid=cand; mwhy=`${cand}满足 ${sc[cand].met}/${sc[cand].known} 条，超过原来的${pm}（${sc[pm].met}/${sc[pm].known}），切换`}
  else mwhy=`维持${pm}（${pm} ${sc[pm].met}/${sc[pm].known}${cand&&cand!==pm?`；${cand} ${sc[cand].met}/${sc[cand].known}，不够切换`:''}）`;
  const sh=lxShort(m,list[i-1]||null,ps,x.avg);
  const r={date:m.date,mid,short:sh.s,mwhy,swhy:sh.why,broke:sh.broke,sc,x};
  r.dbl=r.short==='混沌'&&(mid==='发酵'||mid==='主跌'); r.force=r.short==='混沌'&&mid==='主跌';
  res.push(r); pm=mid; ps=sh.s||ps;
 });
 return res;
}
function lxShort(m,prev,ps,avg){
 if(!prev||!Array.isArray(prev.top)||!prev.top.length||prev.lb==null) return {s:null,why:['前一天没有连板数据，无法判断龙头是否延续'],broke:false};
 const pl=prev.lb, pLead=prev.top.filter(t=>t[2]===pl), pNames=pLead.map(t=>t[1]).join('、');
 const cont=(m.top||[]).filter(t=>pLead.some(p=>p[0]===t[0])&&t[2]===pl+1), broke=!cont.length, why=[];
 if(m.lb!=null&&m.lb<=3){if(broke) why.push(`昨天的最高板${pNames}（${pl} 板）今天没有继续涨停`); why.push(`最高板压到 ${m.lb} 板`); return {s:'结束',why,broke}}
 if(broke){why.push(`昨天的最高板${pNames}（${pl} 板）今天断板`);
  if(ps==='结束'||ps==='混沌'){why.push(`前一天已是${ps}，龙头接连断，资金还没找到方向；今天最高板是${(m.lbNames||[]).join('、')}（${m.lb} 板）`); return {s:'混沌',why,broke}}
  return {s:'结束',why,broke}}
 const cn=cont.map(t=>t[1]).join('、'), hot=m.zt!=null&&m.lbn!=null&&(avg?m.zt>=1.5*avg:m.zt>=150)&&m.lbn>=20;
 why.push(`${cn}继续连板到 ${pl+1} 板`);
 if(hot){why.push(`涨停 ${m.zt} 家${avg?`（近 20 日平均 ${Math.round(avg)} 家）`:''}、连板 ${m.lbn} 家，全面发酵`); return {s:'高潮',why,broke}}
 if(!ps||ps==='结束'||ps==='混沌'){
  if((m.lbNames||[]).length>=2){why.push(`但最高板有 ${m.lbNames.length} 只并列（${m.lbNames.join('、')}），题材还在四处开花`); return {s:'混沌',why,broke}}
  why.push(ps?`前一天是${ps}，新龙头卡位成功`:'新龙头卡位成功'); return {s:'确认',why,broke}}
 const early=cont.some(t=>t[3]>0&&t[3]<=93500), assist=((m.l3||0)+(m.l4||0))>=3||(m.lb2!=null&&m.lb2>=m.lb-1);
 if(early&&assist){why.push(`早盘 ${fmtFbt(cont[0][3])} 就封板，后面有 ${(m.l3||0)+(m.l4||0)} 只 3 板以上助攻`); return {s:'加速',why,broke}}
 if(ps==='加速'||ps==='高潮'){why.push('延续前面的加速'); return {s:'加速',why,broke}}
 why.push(early?'封板早，但跟风助攻不够，仍算确认':'封板不算早，仍算确认'); return {s:'确认',why,broke};
}
let lxCyc=[];
const lxRows=()=>mkts().filter(m=>m.zt!=null);
function lxCompute(){lxCyc=lxCycles(lxRows()); return lxCyc}
const lxLast=()=>lxCyc.length?lxCyc[lxCyc.length-1]:null;
function lxCap(mid,short){const M=MIDS.find(s=>s.n===mid); if(!M) return {txt:'—',max:null}; if(short==='混沌'&&(mid==='发酵'||mid==='主跌')) return {txt:'空仓',max:0}; return {txt:M.cap,max:M.capv[1]}}
function lxAdvice(mid,short){
 const M=MIDS.find(s=>s.n===mid), Sx=SHORTS.find(s=>s.n===short), w=[];
 if(short==='混沌'&&(mid==='发酵'||mid==='主跌')) w.push(`<b style="color:var(--green)">双重叠加：短线混沌＋中级${mid}，空仓。</b>实在想做，只碰可转债。${mid==='主跌'?'原文要求强制空仓三天以上。':''}`);
 else{if(Sx&&Sx.risk) w.push(`短线${short}是最容易亏钱的三段之一：${short==='高潮'?'高潮期反应慢一拍就站岗':'试错成本高'}，只用试错仓。`); if(M&&M.risk) w.push(`中级${mid}轮动快、节奏难抓，不能重仓。`)}
 return w;
}

/* ===== 页首：双周期定位（最近行情）和第一章案例（固定 11/23—12/11） ===== */
const LXSNAP=[
 ['2026-11-23',146,3,14.1,5,['真视通','盛剑科技'],3,['中京电子'],16,130,13,1,2,7.69,0.15,3.08,[['002771','真视通',5,92500],['603324','盛剑科技',5,130303],['002579','中京电子',3,93051]]],
 ['2026-11-24',55,2,55.3,4,['中京电子'],3,['克来机电','长华集团','金新农','东方海洋'],30,25,25,4,1,4.11,0.27,-0.05,[['002579','中京电子',4,92500],['603960','克来机电',3,92501],['605018','长华集团',3,92502],['002548','金新农',3,93151],['002086','东方海洋',3,94551]]],
 ['2026-11-25',51,43,37,5,['中京电子'],4,['金新农','克来机电'],14,37,5,6,3,-1.37,-2.03,-4.19,[['002579','中京电子',5,145448],['002548','金新农',4,92500],['603960','克来机电',4,92501]]],
 ['2026-11-26',65,5,30.9,5,['克来机电'],4,['杭州解百'],14,51,8,4,2,3.22,0.01,0.29,[['603960','克来机电',5,93114],['600814','杭州解百',4,92501],['002651','利君股份',3,92500],['002872','天圣制药',3,92500],['603030','全筑股份',3,95515]]],
 ['2026-11-27',417,0,9.2,6,['克来机电'],4,['利君股份','天圣制药','全筑股份'],29,388,22,3,4,5.8,3.73,11.61,[['603960','克来机电',6,131003],['002651','利君股份',4,93003],['002872','天圣制药',4,93015],['603030','全筑股份',4,93033]]],
 ['2026-11-30',226,0,13.1,5,['全筑股份','天圣制药'],4,['证通电子'],146,80,133,10,3,8.73,1.89,4.02,[['603030','全筑股份',5,92500],['002872','天圣制药',5,93218],['002197','证通电子',4,92500]]],
 ['2026-12-01',65,16,36.9,5,['证通电子'],4,['常山北明','拓维信息','安邦护卫'],21,44,6,11,4,0.35,-0.58,-2.88,[['002197','证通电子',5,92500],['000158','常山北明',4,92500],['002261','拓维信息',4,92500],['603373','安邦护卫',4,92500]]],
 ['2026-12-02',85,0,25.4,6,['证通电子'],5,['常山北明','拓维信息'],12,73,6,1,5,2.53,0.4,0.62,[['002197','证通电子',6,131554],['000158','常山北明',5,92500],['002261','拓维信息',5,112700],['603608','天创股份',4,92500],['002281','光迅科技',4,94327]]],
 ['2026-12-03',88,15,23.5,6,['常山北明'],3,['红太阳'],14,74,12,1,1,1.26,-0.1,-0.8,[['000158','常山北明',6,92500]]],
 ['2026-12-04',37,57,42.2,3,['大唐电信','格尔软件','华映科技'],2,['江南化工','电科网安','神州信息'],10,27,7,3,0,-3.22,-1.24,-4.48,[['600198','大唐电信',3,92501],['603232','格尔软件',3,92501],['000536','华映科技',3,101536]]],
 ['2026-12-07',51,42,31.1,4,['华映科技','格尔软件'],3,['神州信息','博菲电气','电科网安'],10,41,5,3,2,1.66,-0.5,-2.25,[['000536','华映科技',4,92500],['603232','格尔软件',4,92501],['000555','神州信息',3,93003],['001255','博菲电气',3,93348],['002268','电科网安',3,93457]]],
 ['2026-12-08',108,4,18.8,4,['电科网安'],3,['捷荣技术','华立股份','长虹美菱'],13,95,9,3,1,3.51,1.08,1.51,[['002268','电科网安',4,142036],['002855','捷荣技术',3,93006],['603038','华立股份',3,93118],['000521','长虹美菱',3,93133]]],
 ['2026-12-09',53,7,28.4,5,['电科网安'],4,['长虹美菱'],15,38,10,3,2,0.87,-0.12,-1.35,[['002268','电科网安',5,93448],['000521','长虹美菱',4,92500],['000721','西安饮食',3,92500],['603040','新坐标',3,95756],['601579','会稽山',3,145528]]],
 ['2026-12-10',59,1,33.7,4,['西安饮食','会稽山'],3,['银宝山新','诚邦股份','二六三','百傲化学'],13,46,7,4,2,2.82,0.49,1.52,[['000721','西安饮食',4,93112],['601579','会稽山',4,144741],['002786','银宝山新',3,92500],['603316','诚邦股份',3,93010]]],
 ['2026-12-11',57,6,20.8,5,['西安饮食'],3,['峨眉山Ａ','华新精科','东信和平'],15,42,11,3,1,2.19,-0.65,-0.96,[['000721','西安饮食',5,92500],['000888','峨眉山Ａ',3,92500],['603370','华新精科',3,93003],['002017','东信和平',3,94051]]]
].map(a=>({date:a[0],zt:a[1],dt:a[2],zbr:a[3],lb:a[4],lbNames:a[5],lb2:a[6],lb2Names:a[7],lbn:a[8],l1:a[9],l2:a[10],l3:a[11],l4:a[12],prem:a[13],sh:a[14],cyb:a[15],top:a[16]}));
const LXSNAP_IDX={'2026-11-16':{sh:-0.87},'2026-11-17':{sh:-0.5},'2026-11-18':{sh:0.09},'2026-11-19':{sh:-0.28},'2026-11-20':{sh:-1.23}};
function lxCaseCyc(){const keep=lxIdx; lxIdx={...LXSNAP_IDX,...keep}; const r=lxCycles(LXSNAP); lxIdx=keep; return r}
let lxSel=null, lxCaseSel=LXSNAP.length-1;
function lxDrawStrip(svg,list,cyc,sel,info){
 if(!svg) return; const W=svg.clientWidth||svg.parentNode.clientWidth, H=svg.clientHeight||svg.parentNode.clientHeight||320; if(!W) return;
 const n=list.length; if(!n){svg.innerHTML=`<text x="12" y="30" style="fill:var(--mute);font-size:14px">还没有行情数据</text>`; return}
 const mL=44,mR=8,cw=(W-mL-mR)/n, x=i=>mL+(i+.5)*cw, top=26, base=150, dtB=200, rowH=24, r1=214, r2=r1+rowH+4, dateY=r2+rowH+18;
 const zm=Math.sqrt(Math.max(...list.map(m=>m.zt||0),1)), dm=Math.sqrt(Math.max(...list.map(m=>m.dt||0),1)), lbm=Math.max(8,...list.map(m=>m.lb||0));
 const bw=Math.max(4,Math.min(26,cw*.56)), ly=v=>base-6-(v/lbm)*(base-top-12);
 let o=`<text x="2" y="${top-8}" style="fill:var(--mute);font-size:12px;stroke:none">涨停</text><text x="2" y="${dtB+4}" style="fill:var(--mute);font-size:12px;stroke:none">跌停</text>`;
 o+=`<text x="2" y="${r1+16}" style="fill:var(--mute);font-size:13px;stroke:none">中级</text><text x="2" y="${r2+16}" style="fill:var(--mute);font-size:13px;stroke:none">短线</text>`;
 if(sel!=null&&sel>=0) o+=`<rect x="${mL+sel*cw}" y="4" width="${cw}" height="${dateY+4}" rx="4" style="fill:var(--soft)"/>`;
 o+=`<line x1="${mL}" y1="${base}" x2="${W-mR}" y2="${base}" style="stroke:var(--line)"/>`;
 list.forEach((m,i)=>{
  if(m.zt!=null){const h=Math.sqrt(m.zt)/zm*(base-top-4); o+=`<rect x="${x(i)-bw/2}" y="${base-h}" width="${bw}" height="${h}" rx="2" style="fill:var(--red);opacity:.32"/>`; if(cw>=26) o+=`<text x="${x(i)}" y="${base-4}" text-anchor="middle" style="fill:var(--ink);font-size:11px;stroke:none">${m.zt}</text>`}
  if(m.dt!=null&&m.dt>0){const h=Math.sqrt(m.dt)/dm*(dtB-base-14); o+=`<rect x="${x(i)-bw/2}" y="${base+2}" width="${bw}" height="${h}" rx="2" style="fill:var(--green);opacity:.55"/>`; if(cw>=26&&m.dt>=10) o+=`<text x="${x(i)}" y="${base+h+13}" text-anchor="middle" style="fill:var(--mute);font-size:11px;stroke:none">${m.dt}</text>`}
 });
 const pts=list.map((m,i)=>m.lb==null?null:[x(i),ly(m.lb)]);
 for(let i=1;i<pts.length;i++) if(pts[i]&&pts[i-1]) o+=`<line x1="${pts[i-1][0]}" y1="${pts[i-1][1]}" x2="${pts[i][0]}" y2="${pts[i][1]}" style="stroke:var(--ink);stroke-width:2"/>`;
 pts.forEach((p,i)=>{if(p){o+=`<circle cx="${p[0]}" cy="${p[1]}" r="4" style="fill:var(--bg);stroke:var(--ink);stroke-width:2"/>`; if(cw>=16) o+=`<text x="${p[0]}" y="${p[1]-8}" text-anchor="middle" style="fill:var(--ink);font-size:12px;font-weight:700;stroke:none">${list[i].lb}</text>`}});
 cyc.forEach((c,i)=>{
  o+=`<rect x="${mL+i*cw+1}" y="${r1}" width="${Math.max(1,cw-2)}" height="${rowH}" rx="3" style="fill:${lxMidCol(c.mid)}"/>`;
  o+=`<rect x="${mL+i*cw+1}" y="${r2}" width="${Math.max(1,cw-2)}" height="${rowH}" rx="3" style="fill:${lxShortCol(c.short)}${c.dbl?';stroke:var(--ink);stroke-width:2':''}"/>`;
  const lm=list[i]; if(lm&&lm.lxMid&&lm.lxMid!==c.mid) o+=`<circle cx="${mL+(i+1)*cw-6}" cy="${r1+5}" r="3.5" style="fill:var(--ink);stroke:var(--bg);stroke-width:1.5"/>`; if(lm&&lm.lxShort&&lm.lxShort!==c.short) o+=`<circle cx="${mL+(i+1)*cw-6}" cy="${r2+5}" r="3.5" style="fill:var(--ink);stroke:var(--bg);stroke-width:1.5"/>`;
  if(cw>=18){o+=`<text x="${x(i)}" y="${r1+17}" text-anchor="middle" style="fill:#fff;font-size:13px;stroke:none">${(c.mid||'—').slice(0,1)}</text><text x="${x(i)}" y="${r2+17}" text-anchor="middle" style="fill:#fff;font-size:13px;stroke:none">${(c.short||'—').slice(0,1)}</text>`}
 });
 const step=Math.ceil(n/Math.max(1,Math.floor((W-mL)/44)));
 list.forEach((m,i)=>{if(i%step===0||i===n-1) o+=`<text x="${x(i)}" y="${dateY}" text-anchor="middle" style="fill:var(--mute);font-size:12px;stroke:none">${+m.date.slice(5,7)}/${+m.date.slice(8,10)}</text>`});
 list.forEach((m,i)=>{o+=`<rect data-i="${i}" x="${mL+i*cw}" y="0" width="${cw}" height="${dateY+6}" style="fill:transparent;cursor:pointer"/>`});
 svg.setAttribute('viewBox',`0 0 ${W} ${dateY+8}`); svg.style.height=(dateY+8)+'px'; svg.innerHTML=o;
}
function lxDayText(m,c){
 if(!m||!c) return '';
 const tops=(m.lbNames||[]).join('、'), sec=(m.lb2Names||[]).slice(0,3).join('、');
 return `<b>${md(m.date)}</b>　涨停 ${nz(m.zt)}　跌停 ${nz(m.dt)}　炸板率 ${m.zbr==null?'—':m.zbr+'%'}　最高板 ${nz(m.lb)}（${esc(tops)}）　次高 ${nz(m.lb2)}${sec?'（'+esc(sec)+'）':''}　连板 ${nz(m.lbn)} 家　上证 ${fmtPct(m.sh)}${m.cyb!=null?'　创业板 '+fmtPct(m.cyb):''}<br>中级 <b style="color:${lxMidCol(c.mid)}">${c.mid||'—'}</b>：${esc(c.mwhy)}<br>短线 <b style="color:${lxShortCol(c.short)}">${c.short||'—'}</b>：${esc(c.swhy.join('；'))}${c.dbl?'<br><b>双重叠加：空仓日</b>':''}${m.lxMid||m.lxShort?`<br>Claude：中级 ${esc(m.lxMid||'—')} · 短线 ${esc(m.lxShort||'—')}${m.lxNote?'，'+esc(m.lxNote):''}`:''}`;
}
function lxRenderCard(){
 const el=$('#lxcard'); if(!el) return; const rows=lxRows(); const i=lxSel==null?lxCyc.length-1:lxSel, c=lxCyc[i], m=rows[i];
 if(!c){el.innerHTML='<h3>今日双周期定位</h3><p class="small">正在读取最近的收盘数据…每个交易日 15:05 起自动更新。</p>'; return}
 const cap=lxCap(c.mid,c.short), adv=lxAdvice(c.mid,c.short), M=MIDS.find(s=>s.n===c.mid), Sx=SHORTS.find(s=>s.n===c.short);
 el.innerHTML=`<h3>${i===lxCyc.length-1?'今日':''}双周期定位 <small>${md(c.date)}收盘${i===lxCyc.length-1?'':'（点图上最后一天回到最新）'}</small></h3>
 <div class="lxbig"><span style="background:${lxMidCol(c.mid)}">中级 ${c.mid||'—'}</span><span style="background:${lxShortCol(c.short)}">短线 ${c.short||'—'}</span></div>
 <dl><dt>仓位上限</dt><dd><b>${cap.txt}</b></dd>
 ${adv.length?`<dt>风险提示</dt><dd>${adv.join('<br>')}</dd>`:''}
 <dt>可以做什么</dt><dd>${c.dbl?'空仓，或只做可转债':`${M?'中级：'+M.act:''}${Sx?'<br>短线：'+Sx.act:''}`}</dd>
 <dt>为什么这样判</dt><dd class="small">中级：${esc(c.mwhy)}<br>短线：${esc(c.swhy.join('；'))}</dd>
 ${m&&(m.lxMid||m.lxShort)?`<dt>Claude 晚上复盘的判断</dt><dd>中级 <b style="color:${lxMidCol(m.lxMid)}">${esc(m.lxMid||'—')}</b> · 短线 <b style="color:${lxShortCol(m.lxShort)}">${esc(m.lxShort||'—')}</b>${(m.lxMid===c.mid&&m.lxShort===c.short)?'（和机器一致）':'（和机器不同，想想谁对）'}${m.lxNote?`<br><span class="small">${esc(m.lxNote)}</span>`:''}</dd>`:''}</dl>
 <p class="small" style="margin:0">机器按本书规则自动初判，用来练眼力、不是买卖建议。读完第一至三章，试着找出它判错的地方。</p>`;
 const ki=$('#ki-lxhero'); if(ki) ki.innerHTML=lxDayText(m,c);
}
function lxDrawAll(){
 const rows=lxRows(), keep=Math.min(rows.length,30), off=rows.length-keep;
 lxDrawStrip($('#lxstrip'),rows.slice(off),lxCyc.slice(off),lxSel==null?keep-1:lxSel-off);
 const cc=lxCaseCyc(); lxDrawStrip($('#lxcase svg'),LXSNAP,cc,lxCaseSel); const k=$('#ki-lxcase'); if(k) k.innerHTML=lxDayText(LXSNAP[lxCaseSel],cc[lxCaseSel]);
}
document.addEventListener('click',e=>{const r=e.target.closest('svg rect[data-i]'); if(!r) return; const svg=r.closest('svg'), i=+r.dataset.i;
 if(svg.id==='lxstrip'){const rows=lxRows(), off=rows.length-Math.min(rows.length,30); lxSel=off+i; if(lxSel>=rows.length-1) lxSel=null; lxRenderCard(); lxDrawAll()}
 else if(svg.closest('#lxcase')){lxCaseSel=i; lxDrawAll()}});

/* ===== 各章工具 ===== */
const lxTouched=new Set();
document.addEventListener('input',e=>{const t=e.target; if(t&&t.id&&/^lx[a-z]-/.test(t.id)) lxTouched.add(t.id)});
const lxSetVal=(id,v)=>{const el=$('#'+id); if(!el||lxTouched.has(id)||v==null) return; el.value=v};
/* c1 定位器 */
let lxpMid=null, lxpShort=null, lxpUser=false;
function lxpRender(){
 $('#lxp-mid').innerHTML=MIDS.map(s=>`<button type="button" data-lxp="mid" data-v="${s.n}" aria-pressed="${s.n===lxpMid}">${s.n}</button>`).join('');
 $('#lxp-short').innerHTML=SHORTS.map(s=>`<button type="button" data-lxp="short" data-v="${s.n}" aria-pressed="${s.n===lxpShort}">${s.n}</button>`).join('');
 const o=$('#lxp-out'); if(!lxpMid||!lxpShort){o.innerHTML='<span class="small">两个周期各选一个。</span>'; return}
 const cap=lxCap(lxpMid,lxpShort), adv=lxAdvice(lxpMid,lxpShort), M=MIDS.find(s=>s.n===lxpMid), Sx=SHORTS.find(s=>s.n===lxpShort);
 o.innerHTML=`仓位上限：<b style="font-size:20px">${cap.txt}</b>${adv.length?'<br>'+adv.join('<br>'):''}<br><span class="small">中级${lxpMid}：${M.act}<br>短线${lxpShort}：${Sx.look}。能做：${Sx.act}；风险：${Sx.warn}</span>`;
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-lxp]'); if(!b) return; lxpUser=true; if(b.dataset.lxp==='mid') lxpMid=b.dataset.v; else lxpShort=b.dataset.v; $('#lxp-from').textContent='你改过选择；刷新页面会回到最新数据的初判。'; lxpRender()});
/* c2 中级打分 */
const LXM=['sh','sh5','zt','dt','lb','pmax','lbn','avg'];
function lxmCalc(){
 const v=k=>{const s=$('#lxm-'+k).value; return s===''?null:+s};
 const x={sh:v('sh'),sh5:v('sh5'),zt:v('zt'),dt:v('dt'),lb:v('lb'),pmax:v('pmax'),lbn:v('lbn'),avg:v('avg')}; x.shw=(x.sh5!=null&&x.sh!=null)?x.sh5+x.sh:null;
 const sc=lxMidScore(x), best=Object.keys(sc).filter(k=>sc[k].key).sort((a,b)=>sc[b].s-sc[a].s)[0];
 let h=Object.entries(sc).map(([k,r])=>`<div class="lxsc"><b style="color:${lxMidCol(k)}">${k}</b> <span class="small">${r.met}/${r.known} 条${r.key?'':'，关键条件不满足'}</span><ul>${r.conds.map(z=>`<li class="${z.v===null?'na':z.v?'ok':'no'}">${z.v===null?'？':z.v?'✓':'✗'} ${esc(z.t)}${z.key?'（关键）':''}</li>`).join('')}</ul></div>`).join('');
 const rel=(x.zt!=null&&x.avg)?`<p class="small" style="margin:6px 0 0">相对口径：今天涨停是近 20 日平均的 <b>${(x.zt/x.avg).toFixed(1)}</b> 倍${x.zt/x.avg>=1.5?'，明显偏热':x.zt/x.avg<=0.6?'，明显偏冷':''}。</p>`:'';
 $('#lxm-out').innerHTML=(best?`今天最吻合：<b style="font-size:20px;color:${lxMidCol(best)}">${best}</b>（${sc[best].met}/${sc[best].known}）<br><span class="small">中级周期看一段：新阶段满足三分之二以上、且比原阶段更吻合才切换。</span>`:'<b>四个阶段的关键条件都不满足</b>：维持原来的判断。')+rel+h;
}
LXM.forEach(k=>$('#lxm-'+k).addEventListener('input',lxmCalc));
/* c3 短线问答 */
function lxsCalc(){
 const g=k=>$(`#lxs input[data-k="${k}"]`).checked; let s, note='';
 if(g('low')){s='结束'; if(g('mess')) note='高度已压到 3 板以内又题材散乱，明天多半进入混沌。'}
 else if(g('brk')) s=g('mess')?'混沌':'结束';
 else if(g('hot')) s='高潮'; else if(g('acc')) s='加速'; else if(g('conf')) s='确认'; else if(g('mess')) s='混沌';
 const Sx=SHORTS.find(z=>z.n===s);
 $('#lxs-out').innerHTML=Sx?`短线阶段：<b style="font-size:20px;color:${lxShortCol(s)}">${s}</b>${Sx.risk?'　<span class="pill mid">最易亏的三段之一</span>':''}<br><span class="small">盘面：${Sx.look}<br>能做：${Sx.act}<br>风险：${Sx.warn}${note?'<br>'+note:''}</span>`:'<b>看不清。</b><span class="small">按混沌处理，只用首板、二板的小仓试错。</span>';
}
$('#lxs').addEventListener('change',e=>{lxTouched.add('lxs-'+(e.target.dataset.k||'')); lxsCalc()});
/* c4 指数气氛 */
function lxiCalc(){
 const v=k=>{const s=$('#lxi-'+k).value; return s===''?null:+s}, sh=v('sh'), cy=v('cy'), zz=v('zz'), up=v('up'), dn=v('dn'), r=(up!=null&&dn)?up/dn:null, out=[];
 if(sh==null||cy==null){$('#lxi-out').innerHTML='<span class="small">至少要有上证和创业板的涨跌。</span>'; return}
 let t,a;
 if(sh<0&&cy<0&&(r==null||r<0.5)){t='二八齐跌';a='空仓观望'} else if(sh>0&&cy>0&&(r==null||r>2)){t='二八齐涨';a='积极做多'}
 else if((sh>0)!==(cy>0)){t='二八分化';a='谨慎操作，留意风格切换'}
 else if(sh<0&&r!=null&&r>=1){t='指数跌、个股不弱';a='上涨家数反而多于下跌，是权重拖累指数：按情绪周期操作，不必因为指数空仓'}
 else if(sh>0&&r!=null&&r<1){t='指数涨、个股弱';a='下跌家数多于上涨，别被指数骗：控制仓位'}
 else {t=sh>0?'普涨但不够强':'普跌但不算恐慌';a=sh>0?'涨跌比没到 2 倍，按原文不算齐涨：正常操作，不加码':'跌幅不深：控制仓位，不急着空仓'}
 if(zz!=null&&zz>0&&r!=null&&r>=1.5) out.push('另外：中证1000 上涨、涨跌比 1.5 倍以上，小盘气氛好，可以积极做小盘股。');
 if(r==null) out.push('（这一天没有涨跌家数，只按指数判）');
 $('#lxi-out').innerHTML=`<b style="font-size:20px">${t}</b>：${a}${r!=null?`<br><span class="small">涨跌比 ${r.toFixed(2)} : 1</span>`:''}${out.length?'<br><span class="small">'+out.join('<br>')+'</span>':''}`;
}
['sh','cy','zz','up','dn'].forEach(k=>$('#lxi-'+k).addEventListener('input',lxiCalc));
/* c5 龙头打分卡 */
let lxlAuto='';
function lxlPrefill(name){
 const m=lxRows().slice(-1)[0]; if(!m) return; const t=(m.top||[]).find(z=>z[1]===name); const set=(k,v)=>{const el=$(`#lxl input[data-k="${k}"]`); if(el&&!lxTouched.has('lxl-'+k)) el.checked=v};
 if(t){set('top',t[2]===m.lb); set('first',t[3]>0&&t[3]<=93500); set('turn',t[3]!==92500);
  $('#lxl-auto').textContent=`${md(m.date)}：${t[1]} ${t[2]} 板，${t[3]?fmtFbt(t[3])+' 首次封板':''}${t[3]===92500?'（开盘即封，可能是一字）':''}。“连板最高”“率先涨停”“换手”三项已按数据勾选，其余自己判断。`}
 else $('#lxl-auto').textContent=name?'这只不在最新一天的高位连板名单里，七项都要自己判断。':'';
 lxlCalc();
}
function lxlCalc(){
 const n=$$('#lxl input').filter(x=>x.checked).length, nm=$('#lxl-name').value.trim(); let h=nm?`<b>${esc(nm)}</b>：`:'';
 if(!['lead','div','army','big'].some(k=>lxTouched.has('lxl-'+k))){const a=['top','first','turn'].filter(k=>$(`#lxl input[data-k="${k}"]`).checked).length; $('#lxl-out').innerHTML=h+`数据只能判断“连板最高、率先涨停、换手”三项，目前占 ${a} 项；另外四项（带动板块、分歧承接、中军、题材级别）请你自己勾选后再看结论。`; return}
 h+=n>=5?`<b style="color:var(--red)">占 ${n}/7，是这个题材的龙头相。</b>按它的类型（第五章表格）决定买点和卖点。`:n>=3?`<b>占 ${n}/7，有龙头相但还差检验。</b>轻仓，或等分歧后的弱转强确认。`:`<b style="color:var(--green)">只占 ${n}/7，</b>更像跟风或套利单，按第八章“分支套利”处理：次日有利润就走。`;
 $('#lxl-out').innerHTML=h;
}
$('#lxl').addEventListener('change',e=>{lxTouched.add('lxl-'+(e.target.dataset.k||'')); lxlCalc()});
$('#lxl-name').addEventListener('change',()=>lxlPrefill($('#lxl-name').value.trim()));
$('#lxl-name').addEventListener('input',lxlCalc);
/* c6 手法卡 */
const LXH=[
 {n:'1 连板接力',fit:['确认','加速'],c:['题材经过了爆量分歧','你判断题材还能走远、有想象空间','次日弱转强，带动板块发酵（打板版才需要）'],need:2,pos:'分歧先手三成；次日弱转强打板加到五成',out:'先手：次日没有弱转强、低开无承接；打板：次日不加速、平开或低开'},
 {n:'2 反包二波',fit:['结束','混沌','确认'],c:['前期是龙头','回调到 0.618 附近止跌','调整了 4—8 天','题材再次发酵','出现底分型支撑'],need:5,pos:'五成，底分型支撑处打板',out:'跌破支撑'},
 {n:'3 一字板首开',fit:['结束','加速'],c:['龙头昨天首阴分歧','它是一字板的次高，有补涨预期（最好 4 进 5）','开板后平开下杀不超过 3%，或爆量回封'],need:3,pos:'三成',out:'断板或不及预期'},
 {n:'4 切换板',fit:['混沌','高潮','结束'],c:['是市场上的新题材','是新题材的首板'],need:2,pos:'三成试错',out:'不板就走'},
 {n:'5 地天板',fit:['加速','高潮'],c:['你判断次日情绪分歧','但最高或次高仍在一字加速','它是最高、次高或分支龙头','是快速跌停，不是阴跌'],need:4,pos:'三成，跟随翘板',out:'地天失败，次日核按钮出'},
 {n:'6 同身位低吸',fit:['确认','加速'],c:['同一批切换板里有一只一字加速、买不到','它和那只同身位，是板块龙','大约在 4 板分歧时','这不是第三次了'],need:4,pos:'两成',out:'断板就走'},
 {n:'7 可转债',fit:['结束','混沌','确认','加速','高潮'],c:['新题材或题材爆发首日','龙头大单封死、带出板块效应','正股有对应的可转债'],need:3,pos:'三成，竞价买转债',out:'正股炸板'},
 {n:'8 弱转强错杀低吸',fit:['确认','加速'],c:['昨天爆量','今天弱转强','因为大盘或恐慌炸板'],need:3,pos:'三成，回封时低吸',out:'回封失败'},
 {n:'9 次高空间接力',fit:['结束'],c:['最高板今天断板','次高昨天是加速板','次高今天受情绪影响分歧'],need:3,pos:'两成低吸',out:'回封失败'},
 {n:'10 次新首开',fit:['结束','混沌'],c:['情绪龙头有分歧预期','次新股连板在 6 板以内','今天是一字之后第一次打开'],need:3,pos:'三成；次日换手弱转强，第三个板是卖点',out:'不及预期'}
];
function lxhRender(){const i=+$('#lxh-pick').value||0, h=LXH[i]; $('#lxh-ck').innerHTML=h.c.map((t,j)=>`<label><input type="checkbox" data-j="${j}"><span>${esc(t)}</span></label>`).join(''); lxhCalc()}
function lxhCalc(){
 const h=LXH[+$('#lxh-pick').value||0], n=$$('#lxh-ck input').filter(x=>x.checked).length, c=lxLast();
 let fit='';
 if(c&&c.mid&&c.short){
  const ok=c.dbl?h.n.startsWith('7 '):c.mid==='主跌'?['4 切换板','7 可转债','10 次新首开'].includes(h.n):h.fit.includes(c.short);
  fit=`<br><span class="small">按 ${md(c.date)} 的初判（中级${c.mid}、短线${c.short}）：${ok?'这个手法在这个周期<b>可以用</b>':'这个手法在这个周期<b>不太合适</b>'}${c.dbl?'（双重叠加只留可转债）':c.mid==='主跌'?'（中级主跌只留首板轮动、可转债、次新首开）':''}。适用的短线阶段整理自原文各阶段的机会：${h.fit.join('、')}。</span>`;
 }
 $('#lxh-out').innerHTML=(n>=h.need?`<b style="color:var(--red)">条件齐了（${n}/${h.c.length}）</b><br>仓位：${h.pos}<br>出局：${h.out}`:`<b>还差 ${h.need-n} 条</b>（${n}/${h.c.length}）。条件不齐不出手。<br><span class="small">齐了之后：${h.pos}；出局条件：${h.out}</span>`)+fit;
}
$('#lxh-pick').innerHTML=LXH.map((h,i)=>`<option value="${i}">${h.n}</option>`).join('');
$('#lxh-pick').addEventListener('change',lxhRender); $('#lxh-ck').addEventListener('change',lxhCalc);
/* c7 格局还是切换 */
function lxgCalc(){
 const mid=$('#lxg-mid').value, st=$('#lxg-st').value, bk=$('#lxg-bk').value, nw=$('#lxg-new').value, good=mid==='开启'||mid==='高潮', w=[]; let h;
 if(st==='ma5') h='<b style="color:var(--green)">走。</b>跌破 5 日线不谈格局，这是原文的硬规矩。';
 else if(st==='run') h=good?'<b style="color:var(--red)">格局。</b>中级在'+mid+'，龙头可以多拿，拿到首阴甚至反包，不预测断板。':'<b>不格局。</b>中级在'+mid+'，原文没给格局空间：有利润按第八章的卖点走。';
 else if(st==='yin') h=good?'<b style="color:var(--red)">可以低吸，等反包。</b>分两笔：首阴一笔，反包确认再一笔。':'<b style="color:var(--green)">别抄首阴。</b>中级'+mid+'里首阴后的反包大多失败（原文写失败率超过八成）。';
 else h='<b style="color:var(--red)">拿到二波结束。</b>反包成功后可以格局到二波走完，跌破 5 日线再卖。';
 if(bk==='hot') w.push('板块全面发酵、跟风大量连板：跟风股都是卖点，留意低位新题材准备切换。');
 if(nw==='y') w.push('新主流在吸走资金：板块挤压效应，考虑切换到新主流。');
 $('#lxg-out').innerHTML=h+(w.length?'<br><span class="small">'+w.join('<br>')+'</span>':'');
}
['lxg-mid','lxg-st','lxg-bk','lxg-new'].forEach(k=>$('#'+k).addEventListener('change',e=>{lxTouched.add(k); lxgCalc()}));
/* c8 卖点决策 */
function lxxCalc(){
 const t=$('#lxx-type').value, g=k=>$(`#lxx input[data-k="${k}"]`).checked; let h;
 if(g('weak')) h='<b style="color:var(--green)">竞价就卖。</b>判断明天震荡、接力不行，缩量高开直接砸（错题集）。';
 else if(t==='space'){ if(g('left')) h='<b style="color:var(--green)">卖掉剩下的三分之一。</b>反包走完、跌破 5 日线。'; else if(g('brk')) h='<b>先卖三分之二。</b>留三分之一，走完反包、跌破 5 日线再卖。'; else h=g('hot')?'<b style="color:var(--red)">拿住。</b>赚钱效应回暖、高潮期间，空间龙头一直拿。':'<b>拿着，但盯紧断板。</b>赚钱效应已经不在回暖或高潮中，断板就先卖三分之二。'}
 else if(t==='arb') h=g('profit')?'<b style="color:var(--green)">走。</b>套利单第二天有利润就走，别拿成长线。':'<b>没利润也别加仓。</b>套利单的逻辑是次日溢价；溢价没出来，逻辑就弱了，按止损四条处理。';
 else { if(g('zb')||g('brk')) h=g('emo')?'<b>先别急着卖。</b>情绪超预期（最高或次高还在一字加速），分支龙平开、低开急杀往往能吃到情绪溢价。':'<b style="color:var(--green)">卖。</b>分支龙头当天炸板就卖。'; else h='<b>拿着。</b>没炸板、没断板，按计划持有。'}
 $('#lxx-out').innerHTML=h;
}
$('#lxx-type').addEventListener('change',lxxCalc); $('#lxx').addEventListener('change',lxxCalc);
/* c9 仓位上限与空仓检查 */
function lxwCalc(){
 const mid=$('#lxw-mid').value, sh=$('#lxw-short').value, lb=$('#lxw-lb').value===''?null:+$('#lxw-lb').value, dt=$('#lxw-dt').value===''?null:+$('#lxw-dt').value, now=+$('#lxw-now').value||0;
 const flags=[]; if(mid==='主跌'&&sh==='混沌') flags.push('中级主跌＋短线混沌：强制空仓三天以上'); else if(sh==='混沌'&&mid==='发酵') flags.push('双重叠加（短线混沌＋中级发酵）：立即空仓');
 if(lb!=null&&lb<4) flags.push(`最高板只有 ${lb} 板，压到 4 板以下：空仓`); if(dt!=null&&dt>20) flags.push(`跌停 ${dt} 家，超过 20 家：空仓`);
 const M=MIDS.find(s=>s.n===mid), max=flags.length?0:M.capv[1];
 let h=flags.length?`<b style="font-size:20px;color:var(--green)">空仓</b><br>${flags.join('<br>')}`:`仓位上限：<b style="font-size:20px">${M.cap}</b>`;
 if(!flags.length&&SHORTS.find(s=>s.n===sh).risk) h+=`<br><span class="small">短线${sh}是最易亏的三段之一：上限之内也只用试错仓。</span>`;
 h+=`<br><span class="small">${now>max?`你现在 ${now} 成，超了 ${now-max} 成：明天先减最弱的那只。`:`你现在 ${now} 成，在上限之内。`}第二天博弈超空间只用三成。</span>`;
 $('#lxw-out').innerHTML=h;
}
['lxw-mid','lxw-short'].forEach(k=>$('#'+k).addEventListener('change',()=>{lxTouched.add(k); lxwCalc()})); ['lxw-lb','lxw-dt','lxw-now'].forEach(k=>$('#'+k).addEventListener('input',lxwCalc));
/* c10 每周小账本 */
function lxkCalc(){
 const v=k=>Math.max(0,+$('#lxk-'+k).value||0), n=v('n'), l=Math.min(v('l'),n), c=Math.min(v('c'),l), o=Math.min(v('o'),l);
 const pc=l?Math.round(c/l*100):0, po=l?Math.round(o/l*100):0;
 $('#lxk-out').innerHTML=l?`亏损 ${l} 笔里：周期判断错 <b>${pc}%</b>，不在模式内 <b>${po}%</b>。<br><span class="small">${pc>=50?'一半以上亏在周期误判：下周每天先做完页首的双周期定位再下单，重读第二、三章。':po>=40?'模式外的单子亏得多：下周只做第六章里条件齐了的手法。':'亏损分布还算正常：亏钱可以接受，操作不能变形。'}</span>`:'<span class="small">本周没有亏损单，记得也复盘赚钱的单是不是模式内的。</span>';
}
['n','l','c','o'].forEach(k=>$('#lxk-'+k).addEventListener('input',lxkCalc));

/* ===== 用最新数据刷新：页首、各工具（用户改过的字段不覆盖） ===== */
function lxRefresh(){
 lxCompute(); if(lxSel!=null&&lxSel>=lxCyc.length) lxSel=null; lxRenderCard(); lxDrawAll();
 const rows=lxRows(), m=rows[rows.length-1], c=lxLast(); if(!m||!c){lxpRender(); return}
 if(!lxpUser){lxpMid=c.mid; lxpShort=c.short; $('#lxp-from').textContent=`已按 ${md(m.date)} 收盘的机器初判选好，可以改着试。`} lxpRender();
 const x=c.x; ['sh','sh5','zt','dt','lb','pmax','lbn'].forEach(k=>lxSetVal('lxm-'+k,x[k])); lxSetVal('lxm-avg',x.avg==null?null:Math.round(x.avg)); $('#lxm-from').textContent=`数字按 ${md(m.date)} 收盘自动填好，可以改。`; lxmCalc();
 const set=(k,v)=>{const el=$(`#lxs input[data-k="${k}"]`); if(el&&!lxTouched.has('lxs-'+k)) el.checked=!!v};
 set('brk',c.broke); set('low',m.lb!=null&&m.lb<=3); set('mess',c.short==='混沌'); set('conf',c.short==='确认'); set('acc',c.short==='加速'); set('hot',c.short==='高潮');
 $('#lxs-from').textContent=`已按 ${md(m.date)} 收盘预先勾好（机器初判：${c.short||'—'}），可以改。`; lxsCalc();
 lxSetVal('lxi-sh',m.sh); lxSetVal('lxi-cy',m.cyb); lxSetVal('lxi-zz',m.zz1000); lxSetVal('lxi-up',m.up); lxSetVal('lxi-dn',m.down); $('#lxi-from').textContent=`已按 ${md(m.date)} 收盘自动填好${m.up==null?'（这一天没有涨跌家数）':''}，可以改。`; lxiCalc();
 $('#lxl-dl').innerHTML=(m.top||[]).map(t=>`<option value="${esc(t[1])}">`).join('');
 if(!lxTouched.has('lxl-name')&&!$('#lxl-name').value&&m.lbNames&&m.lbNames[0]){$('#lxl-name').value=m.lbNames[0]} lxlPrefill($('#lxl-name').value.trim());
 lxhCalc();
 lxSetVal('lxg-mid',c.mid); $('#lxg-from').textContent=`中级周期已按 ${md(m.date)} 的初判选好。`; lxgCalc();
 lxSetVal('lxw-mid',c.mid); lxSetVal('lxw-short',c.short); lxSetVal('lxw-lb',m.lb); lxSetVal('lxw-dt',m.dt); $('#lxw-from').textContent=`已按 ${md(m.date)} 收盘自动填好，可以改。`; lxwCalc();
 rvAuto(false);
}
function lxInitTools(){lxpRender(); lxmCalc(); lxsCalc(); lxiCalc(); lxlCalc(); lxhRender(); lxgCalc(); lxxCalc(); lxwCalc(); lxkCalc()}

/* ===== 每日复盘（原文十四项），复盘记录和养家那本的情绪日记一样两端同步 ===== */
const SAMPLE=[{id:'s1',sample:true,d:'示例',mid:'发酵',short:'确认',lb:'5板 西安饮食',lb2:'3板 峨眉山Ａ等',lad:'4板以上 1、3板 3、2板 11、首板 42',emo:'涨停57 跌停6 炸板率20.8%',main:'大消费/旅游',lead:'西安饮食',br:'景区',brl:'峨眉山Ａ',mkt:'上证-0.65% 创业板-0.96%',exp:'龙头冲 6 板，看分歧日承接',hold:'',plan:'中级发酵只用三成以内：龙头分歧日低吸一成，次日不弱转强就走'}];
let log=LS.get('lx_log',null); if(!Array.isArray(log)) log=SAMPLE.slice();
let logDead=LS.get('lx_logdel',[]); if(!Array.isArray(logDead)) logDead=[];
function logDel(id){if(!logDead.includes(id)){logDead.push(id); logDead=logDead.slice(-400); LS.set('lx_logdel',logDead)}}
const RV=['d','lb','lb2','lad','mid','short','emo','main','lead','br','brl','hold','mkt','exp','plan'];
$('#rv-mid').innerHTML=MIDS.map(s=>`<option>${s.n}</option>`).join(''); $('#rv-short').innerHTML=SHORTS.map(s=>`<option>${s.n}</option>`).join('');
const rvTouched=new Set(); RV.forEach(k=>{const el=$('#rv-'+k); if(el) el.addEventListener('input',()=>rvTouched.add(k))});
function rvAuto(force){
 const rows=lxRows(), m=rows[rows.length-1], c=lxLast(); if(!m) return;
 const put=(k,v)=>{if(v==null||v==='') return; if(force||!rvTouched.has(k)){const el=$('#rv-'+k); if(el) el.value=v}};
 put('d',m.date); put('lb',`${nz(m.lb)}板 ${(m.lbNames||[]).join('、')}`); put('lb2',m.lb2==null?'':`${m.lb2}板 ${(m.lb2Names||[]).slice(0,4).join('、')}${(m.lb2Names||[]).length>4?'等':''}`);
 put('lad',m.l1==null?'':`4板以上 ${m.l4}、3板 ${m.l3}、2板 ${m.l2}、首板 ${m.l1}`); if(c){put('mid',c.mid); put('short',c.short)}
 put('emo',`涨停${nz(m.zt)} 跌停${nz(m.dt)} 炸板率${m.zbr==null?'—':m.zbr+'%'} 昨涨停今日${fmtPct(m.prem)}`);
 put('mkt',`上证${fmtPct(m.sh)}${m.cyb!=null?' 创业板'+fmtPct(m.cyb):''}${m.up!=null?` 涨${m.up}/跌${m.down}`:''}`);
 $('#rv-dl').innerHTML=[...new Set([...(m.top||[]).map(t=>t[1]),...(m.ztList||[])])].slice(0,300).map(n=>`<option value="${esc(n)}">`).join('');
 if(force) rvTouched.clear();
}
function rvText(r){const L={d:'日期',lb:'最高板',lb2:'次高板',lad:'空间梯队',main:'主线',lead:'主线龙头',br:'分支',brl:'分支龙头',mid:'中级周期',short:'短线周期',emo:'情绪指标',mkt:'市场表现',exp:'明日预期',hold:'持有个股',plan:'交易计划'}; return Object.keys(L).filter(k=>r[k]).map(k=>`${L[k]}：${r[k]}`).join('\n')}
function renderLog(){
 $('#logbody').innerHTML=log.length?log.map(r=>`<tr><td data-l="日期">${r.sample?'<span class="tag">示例</span>':esc(r.d)}</td><td data-l="周期"><span style="color:${lxMidCol(r.mid)}">${esc(r.mid||'')}</span> / <span style="color:${lxShortCol(r.short)}">${esc(r.short||'')}</span></td><td data-l="最高板">${esc(r.lb||'')}</td><td data-l="主线 / 龙头">${esc(r.main||'')}${r.lead?' · '+esc(r.lead):''}</td><td data-l="交易计划">${esc(r.plan||'')}${r.exp?`<br><span class="small">预期：${esc(r.exp)}</span>`:''}</td><td><button class="btn sm" type="button" data-copy="${esc(r.id)}">复制</button> <button class="btn sm" type="button" data-del="${esc(r.id)}" aria-label="删除这条">删</button></td></tr>`).join(''):'<tr><td colspan="6" class="small">还没有复盘记录。</td></tr>';
 const hasS=log.some(r=>r.sample); $('#delsample').hidden=!hasS; $('#samplenote').hidden=!hasS;
}
$('#rvform').addEventListener('submit',e=>{e.preventDefault();
 const r={id:Date.now().toString(36),at:Date.now()}; RV.forEach(k=>{const el=$('#rv-'+k); r[k]=el?String(el.value).trim().slice(0,200):''}); if(!r.d) r.d=today;
 if(!r.main&&!r.plan){$('#rv-msg').textContent='至少写上主线或交易计划再保存。'; return}
 const old=log.find(x=>!x.sample&&x.d===r.d); if(old){logDel(old.id); log=log.filter(x=>x!==old)}
 log.unshift(r); LS.set('lx_log',log); renderLog(); recPush('rec'); $('#rv-msg').textContent=`已保存 ${r.d} 的复盘${old?'（替换了同一天的旧记录）':''}。`;
 ['main','lead','br','brl','hold','exp','plan'].forEach(k=>{const el=$('#rv-'+k); if(el) el.value=''}); rvTouched.clear(); rvAuto(true);
});
$('#rv-fill').addEventListener('click',()=>{rvAuto(true); $('#rv-msg').textContent='已按最新收盘重新填入自动数字。'});
$('#rv-copy').addEventListener('click',async()=>{const r={}; RV.forEach(k=>{const el=$('#rv-'+k); r[k]=el?el.value.trim():''}); try{await navigator.clipboard.writeText(rvText(r)); $('#rv-msg').textContent='已复制。'}catch(e){$('#rv-msg').textContent='复制失败，请手动选中复制。'}});
$('#logbody').addEventListener('click',async e=>{const c=e.target.closest('[data-copy]'); if(c){const r=log.find(x=>x.id===c.dataset.copy); if(r){try{await navigator.clipboard.writeText(rvText(r)); c.textContent='已复制'}catch(err){}} return}
 const b=e.target.closest('[data-del]'); if(!b) return; logDel(b.dataset.del); log=log.filter(r=>r.id!==b.dataset.del); LS.set('lx_log',log); renderLog(); recPush('rec');});
$('#delsample').addEventListener('click',()=>{log.filter(r=>r.sample).forEach(r=>logDel(r.id)); log=log.filter(r=>!r.sample); LS.set('lx_log',log); renderLog(); recPush('rec');});
/* 养家那本的“体系卡”同步字段，这本没有：留空，保持同步代码通用 */
const SYK=[]; const sySaved={};
