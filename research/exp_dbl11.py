"""双涨停 + 三低 + 定稿选股 + 起涨点买 + 盘中 5% 止损，配各种止盈 / 最长持有天数。原 exp_dbl4：双涨停 + 三低（用户定义：价 ≤ 10 元、低位、市值 ≤ 200 亿）+ 板上换手分档；买点 / 持有天数对比（2026-12-09）。总市值 2023 年以前用本地 total_mv（元），之后用流通市值近似。在 research 目录下运行。"""
import sys; sys.path.insert(0,'.')
from pathlib import Path
import numpy as np, pandas as pd
import exp_hot as H, exp_dbl as D, exp_dbl3 as D3
W=H.load_panel('/home/claude/data','/home/claude/hot_p'); mret=H.market_ew(W)
dates,syms=W['close'].index,W['close'].columns
E=D.find_events(W,D.regime(list(dates)))
rc,fc=D3.raw_panel('/home/claude/data','/home/claude/hot_p',dates,syms)
a=pd.concat([pd.read_parquet(f,columns=['date','code','total_mv']) for f in sorted(Path('/home/claude/data').glob('daily_20*.parquet'))])
a['date']=pd.to_datetime(a.date).dt.strftime('%Y-%m-%d')
tm=a.pivot(index='date',columns='code',values='total_mv').reindex(index=dates,columns=syms)   # 单位：元
TM=tm.to_numpy(); FC=fc.to_numpy(); RC=rc.to_numpy(); d0=(E.d1-1).to_numpy(); jj=E.j.to_numpy()
cap=np.where(np.isfinite(TM[d0,jj]),TM[d0,jj],FC[d0,jj])/1e8      # 2023 年以前总市值，之后用流通市值近似
E['cap']=cap; E['lowp']=RC[d0,jj]<=30; E['lowc']=E.cap<=200
TO=W['to'].to_numpy(); E['tob']=np.maximum(E.to1,E.to2)
base=E.lowp&E.low&E.lowc
m=base&(E.tob<10)
S=D.Sim(W,mret); rows=[]
C,O,H,L,UC,DO=S.C,S.O,S.H,S.L,S.UC,S.DO
def ma5(j,d): return np.nanmean(C[d-4:d+1,j])
def run(ev,k,px,tp,cap,stop=0.05):
    """返回 [(价格, 比例, 日)]。止损：盘中碰到买入价×(1-stop) 就卖（开盘更低按开盘）。止盈方式 tp 见下。cap = 最长持有天数，到期收盘卖。"""
    j=ev.j; sl=px*(1-stop); out=[]; left=1.0; peak=px; half=False
    for d in range(k, min(k+cap, S.n-1)):
        if not np.isfinite(C[d,j]): continue
        if d>k:
            o,h,l=O[d,j],H[d,j],L[d,j]
            # 止损（先于止盈判断，保守）
            cur_sl=sl
            if tp.startswith('保本') and half: cur_sl=max(sl,px)
            if tp.startswith('回撤') and peak>=px*1.10: cur_sl=max(sl,peak*0.92)
            if l<=cur_sl:
                out.append((min(o,cur_sl),left,d)); return out
            # 固定止盈
            for name,x in (('全卖+8%',0.08),('全卖+10%',0.10),('全卖+15%',0.15),('全卖+20%',0.20)):
                if tp==name and h>=px*(1+x):
                    out.append((max(o,px*(1+x)),left,d)); return out
            if tp in ('半仓+10%后破5日线','保本：半仓+10%后破5日线','半仓+10%后拿满') and not half and h>=px*1.10:
                out.append((max(o,px*1.10),0.5,d)); left=0.5; half=True
            if tp=='回到二板收盘价全卖' and h>=ev.c2:
                out.append((max(o,ev.c2),left,d)); return out
            if tp=='回到一板收盘价全卖' and h>=ev.c1:
                out.append((max(o,ev.c1),left,d)); return out
            peak=max(peak,h)
        c=C[d,j]
        if half and tp in ('半仓+10%后破5日线','保本：半仓+10%后破5日线') and c<ma5(j,d) and d>k:
            kk,p=S._sell_open(j,d)
            out.append(((p if kk is not None else c),left,(kk if kk is not None else d))); return out
        if tp=='涨停断板卖' and d>k and UC[d-1,j] and not UC[d,j]:
            kk,p=S._sell_open(j,d)
            out.append(((p if kk is not None else c),left,(kk if kk is not None else d))); return out
    d=min(k+cap-1,S.n-1)
    while d>k and not np.isfinite(C[d,j]): d-=1
    out.append((C[d,j],left,d)); return out
TPS=['不设止盈（拿满）','全卖+8%','全卖+10%','全卖+15%','全卖+20%','半仓+10%后拿满','半仓+10%后破5日线','保本：半仓+10%后破5日线',
     '回撤：浮盈10%后从最高回落8%卖','回到一板收盘价全卖','回到二板收盘价全卖']
for cap in (10,20):
  for tp in TPS:
    rs=[]
    for ev in E[m].itertuples():
        k,px=S.buy(ev,ev.p0)
        if k is None or k+cap>=S.n: continue
        xs=run(ev,k,px,tp,cap)
        ret=sum(w*(p/px-1) for p,w,_ in xs)-D.COST; last=max(d for _,_,d in xs)
        rs.append({'ret':ret,'ex':ret,'days':last-k+1,'date':ev.date,'bull':ev.bull,'sl':any(p<=px*0.951 and d>k for p,_,d in xs)})
    R=pd.DataFrame(rs); st=D.stats(R,f'止损5%｜{tp}｜最长{cap}天'); st['止损比例']=R.sl.mean(); st['最差1%']=R.ret.quantile(0.01); st['最差单笔']=R.ret.min()
    rows.append(st)
Sm=pd.DataFrame(rows); Sm.to_csv('/home/claude/dbl3/dbl11_summary.csv',index=False,encoding='utf-8-sig')
pd.set_option('display.width',300); pd.set_option('display.max_columns',20); pd.set_option('display.max_rows',80)
print(Sm[['方案','笔数','平均收益','中位','胜率','止损比例','平均天数','最差5%','最好5%','最差单笔','年份为正','2015-20','2021-26']].round(4).to_string(index=False))
