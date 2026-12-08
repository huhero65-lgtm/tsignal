"""量化主线买入再研究（2026-12-08 下午）。买点时机已穷举过（4.22、4.26），这次换三个方向：
1) 事件筛选：开主线那天能看到的特征，哪些能区分“判断对 / 错”（主线准确率是盈亏的主要来源）。
   每个特征按三分位分组，看事件超额（A10b+N510A）和“对”的比例；前后两半时期分开看是否同向。
2) 选股：同一主线换选股方法（现行：近 20 日涨幅最高的 3 只）。
3) 板块择时：概念指数回到自己的 10 日线 × 1.01（且仍在 20 日线上）时，次日开盘买候选股。
  python research/exp_qbuy2.py 本地数据目录 拉取数据目录 输出目录
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp_hot as H  # noqa: E402
import exp_hot6 as H6  # noqa: E402


class SimS(H6.Sim6):
    def entry(self, kind, j, t):
        if kind == "A10b":
            return H6.Sim6.entry(self, "A10b", j, t)
        if kind == "BB":
            b = self.B[self._bcode].to_numpy() if self._bcode in self.B else None
            if b is None:
                return []
            for d in range(t + 1, min(t + H.WIN, self.n - 2)):
                w10, w20 = b[d - 9:d + 1], b[d - 19:d + 1]
                if np.isfinite(w20).all() and b[d] <= w10.mean() * 1.01 and b[d] >= w20.mean():
                    return self._next_open(j, d)
            return []
        raise ValueError(kind)


def pick(S, members, e, t, how, seed=0):
    cand = [(s, S.col[s]) for s in members.get(e.code, []) if s in S.col and S.eligible(S.col[s], t)
            and np.nan_to_num(S.turn5(S.col[s], t), nan=0) >= 5]
    ok = [x for x in cand if np.nan_to_num(S.corr(x[1], t, e.code), nan=0) >= 0.5]
    r20 = lambda x: np.nan_to_num(S.r20(x[1], t), nan=-9)          # noqa: E731
    if how == "现行·20日涨幅最高":
        key = lambda x: -r20(x)                                     # noqa: E731
    elif how == "20日涨幅第4-6名":
        return sorted(ok, key=lambda x: -r20(x))[3:6]
    elif how == "成交额最大":
        key = lambda x: -np.nan_to_num(np.nanmean(S.A[t - 4:t + 1, x[1]]), nan=0)   # noqa: E731
    elif how == "离10日线最近":
        key = lambda x: abs(np.nan_to_num(S.C[t, x[1]] / S.ma(x[1], t, 10) - 1, nan=9))  # noqa: E731
    elif how.startswith("和板块最相关"):
        key = lambda x: -np.nan_to_num(S.corr(x[1], t, e.code), nan=0)            # noqa: E731
    elif how.startswith("随机"):
        rng = np.random.default_rng(seed * 100003 + t)
        ok = list(ok); rng.shuffle(ok)
        return ok[:3]
    else:
        raise ValueError(how)
    watch = sorted([x for x in cand if x[0] in H.WATCH], key=lambda x: -r20(x))[:3] if (how.startswith("现行") or how.endswith("自选优先")) else []
    return (watch + [x for x in sorted(ok, key=key) if x not in watch])[:3]


def run_ev(S, e, picks, entry):
    t = int(e.i)
    trades = [{**tr, "symbol": s} for s, j in picks for tr in S.trade(entry, "N510A", j, t, e.code)]
    return {"filled": sum(tr["w"] for tr in trades), "ev_ex": sum(tr["w"] * tr["ex"] for tr in trades) / 3, "trades": trades}


def features(S, B, mret, ev, members):
    mk = (1 + mret).cumprod()
    bwide = B
    trig_days = {}
    for e in ev.itertuples():
        trig_days.setdefault(e.i, 0)
    rows = []
    idx_all = ev.i.to_numpy()
    for e in ev.itertuples():
        t = e.i
        b = bwide[e.code].to_numpy() if e.code in bwide else None
        f = {"i": t, "code": e.code}
        if b is not None and np.isfinite(b[t - 60:t + 1]).all():
            f["板块20日相对强度"] = e.rs20
            f["板块5日涨幅"] = b[t] / b[t - 5] - 1
            f["板块离10日线"] = b[t] / b[t - 9:t + 1].mean() - 1
            f["板块60日位置"] = (b[t] - b[t - 59:t + 1].min()) / max(b[t - 59:t + 1].max() - b[t - 59:t + 1].min(), 1e-9)
        m = mk.to_numpy()
        f["大盘20日涨幅"] = m[t] / m[t - 20] - 1
        f["大盘离20日线"] = m[t] / m[t - 19:t + 1].mean() - 1
        f["同期新主线数"] = int(((idx_all >= t - 4) & (idx_all <= t)).sum())
        mem = [S.col[s] for s in members.get(e.code, []) if s in S.col]
        if mem:
            c = S.C[t, mem]; ma20 = np.nanmean(S.C[t - 19:t + 1, mem], axis=0)
            f["成分股站上20日线比例"] = np.nanmean(c >= ma20)
            r = S.C[t, mem] / S.C[t - 20, mem] - 1
            f["成分股20日涨幅中位"] = np.nanmedian(r)
            f["领涨集中度"] = np.nanmean(np.sort(r[np.isfinite(r)])[-3:]) - np.nanmedian(r) if np.isfinite(r).sum() >= 5 else np.nan
        prev = ev[(ev.code == e.code) & (ev.i < t) & (ev.i >= t - 250)]
        f["一年内热过几次"] = len(prev)
        rows.append(f)
    return pd.DataFrame(rows)


def main(local, fetched, out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    W = H.load_panel(local, fetched)
    mret = H.market_ew(W)
    names, members, B = H.load_boards(fetched, W)
    ev = H.find_events(B, mret, names, members, set(W["close"].columns))
    ev = ev[ev.i <= len(W["close"].index) - 61].reset_index(drop=True)
    S = SimS(W, B, mret)
    hows = ["现行·20日涨幅最高"] if "--feat" in sys.argv else ["现行·20日涨幅最高", "和板块最相关", "和板块最相关·自选优先"] if "--sel2" in sys.argv else \
        ["现行·20日涨幅最高", "20日涨幅第4-6名", "成交额最大", "离10日线最近", "和板块最相关"] + [f"随机{k}" for k in range(10)]
    rows = []
    for _, e in ev.iterrows():
        t = int(e.i)
        S._bcode, S._ec = e.code, {}
        for how in hows:
            p = pick(S, members, e, t, how, seed=int(how[2:]) if how.startswith("随机") else 0)
            for en in (["A10b", "BB"] if how.startswith("现行") else ["A10b"]):
                r = run_ev(S, e, p, en)
                rows.append({"layer": how, "entry": en, "exit": "N510A", "date": e.date, "code": e.code, "name": e["name"],
                             "cls": e.cls, "fwd40": e.fwd40, "i": t, "slots": 3, **r})
    R = pd.DataFrame(rows)
    R.drop(columns="trades").to_csv(out / "qbuy2_events.csv", index=False, encoding="utf-8-sig")
    T = pd.DataFrame([{**tr, "layer": r.layer, "entry": r.entry, "exit": r.exit, "date": r.date, "cls": r.cls}
                      for r in R.itertuples() for tr in r.trades])
    Sm = H.summarize(R, T, out)
    if "--feat" not in sys.argv:
        Sm.to_csv(out / "qbuy2_select.csv", index=False, encoding="utf-8-sig")
    pd.set_option("display.width", 300); pd.set_option("display.max_columns", 30)
    print(Sm[["样本", "买点", "成交率", "每笔超额", "事件超额", "判断对", "判断错", "盈亏平衡准确率", "年份为正"]].round(4).to_string(), flush=True)

    base = R[(R.layer == "现行·20日涨幅最高") & (R.entry == "A10b")].set_index(["i", "code"])
    F = features(S, B, mret, ev, members).set_index(["i", "code"])
    F = F.join(base[["ev_ex", "cls", "fwd40", "date"]])
    F.to_csv(out / "qbuy2_features.csv", encoding="utf-8-sig")
    res = []
    half = F.date.astype(str) < "2021"
    for col in [c for c in F.columns if c not in ("ev_ex", "cls", "fwd40", "date")]:
        x = F[col]
        if x.notna().sum() < 100:
            continue
        q = pd.qcut(x.rank(method="first"), 3, labels=["低", "中", "高"])
        for lab in ["低", "中", "高"]:
            m = q == lab
            res.append({"特征": col, "分组": lab, "范围": f"{x[m].min():.3g}~{x[m].max():.3g}", "事件数": int(m.sum()),
                        "事件超额": F.ev_ex[m].mean(), "判断对比例": (F.cls[m] == "对").mean(), "判断错比例": (F.cls[m] == "错").mean(),
                        "前半(2015-20)事件超额": F.ev_ex[m & half].mean(), "后半(2021-26)事件超额": F.ev_ex[m & ~half].mean()})
    Fs = pd.DataFrame(res)
    Fs.to_csv(out / "qbuy2_feature_summary.csv", index=False, encoding="utf-8-sig")
    print(Fs.round(4).to_string(), flush=True)


if __name__ == "__main__":
    main(*[a for a in sys.argv[1:] if not a.startswith("--")][:3])
