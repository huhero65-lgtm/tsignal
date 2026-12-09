"""双涨停 + 三低 + 定稿规则按板块拆分：价 ≤ 30、低位、市值 ≤ 200 亿、板上换手 < 10%，挂起点，拿 10 天；主板 / 创业板 / 科创板。原 exp_dbl4：双涨停 + 三低（用户定义：价 ≤ 10 元、低位、市值 ≤ 200 亿）+ 板上换手分档；买点 / 持有天数对比（2026-12-09）。总市值 2023 年以前用本地 total_mv（元），之后用流通市值近似。在 research 目录下运行。"""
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
code=E.symbol.str[:3]
E['board']=np.where(code.isin(['300','301']),'创业板',np.where(code.isin(['688','689']),'科创板',np.where(E.symbol.str.endswith('.BJ'),'北交所','主板')))
E['cy20']=(E.board=='创业板')&(E.date>='2020-08-24')
sets={'全部':m,'主板':m&(E.board=='主板'),'创业板（全部）':m&(E.board=='创业板'),'创业板 20cm（2020-08-24 起）':m&E.cy20,
      '创业板 10cm（之前）':m&(E.board=='创业板')&~E.cy20,'科创板':m&(E.board=='科创板'),
      '主板（2020-08-24 起，同期对比）':m&(E.board=='主板')&(E.date>='2020-08-24'),
      '主板·沪市 60':m&(E.board=='主板')&E.symbol.str.endswith('.SH'),'主板·深市 00':m&(E.board=='主板')&E.symbol.str.endswith('.SZ')}
S=D.Sim(W,mret); rows=[]
for nm,mm in sets.items():
    rs=[]
    for ev in E[mm].itertuples():
        r=S.trade(ev,'都挂起点',hold=10)
        if r: rs.append({**r,'date':ev.date,'bull':ev.bull})
    R=pd.DataFrame(rs)
    if not len(R): continue
    st=D.stats(R,nm); st['事件']=int(mm.sum()); st['成交率']=len(R)/max(int(mm.sum()),1)
    for v,lab in ((True,'牛市'),(False,'熊市')):
        g=R[R.bull==v]; st[f'{lab}笔数']=len(g); st[f'{lab}平均']=g.ret.mean()
    st['每年笔数']=len(R)/R.date.str[:4].nunique()
    rows.append(st)
Sm=pd.DataFrame(rows); Sm.to_csv('/home/claude/dbl3/dbl9_summary.csv',index=False,encoding='utf-8-sig')
pd.set_option('display.width',300); pd.set_option('display.max_columns',20); pd.set_option('display.max_rows',80)
print(Sm[['方案','笔数','每年笔数','平均收益','中位','胜率','最差5%','最好5%','年份为正','2015-20','2021-26','牛市平均','熊市平均']].round(4).to_string(index=False))
