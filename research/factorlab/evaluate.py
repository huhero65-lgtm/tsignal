"""单因子体检。所有因子同一套口径：

- 预处理：股票池里能买的股票，每天截面排名（0–1，平均名次）；去极值、标准化都包含在排名里。
- 中性化：排名对“流通市值排名 + 行业”做截面回归取残差（先按行业去均值，再对市值回归，等价于带行业哑变量的回归）。
- RankIC：每天截面上因子排名和未来 h 日收益排名的相关系数。t 值每 h 天取一次（不重叠）算；ICIR = IC 均值 / IC 标准差（日度）。
- 逐年：样本内每年的 5 日 IC 均值，看方向和全期是否一致。
- 10 组：按排名分 10 组，各组未来 5 日收益减当天股票池平均；方向按样本内 IC 定（“好的一头” = 第 10 组）。
- 换手：好的一头（前 10%）5 天后还在前 10% 的比例，1 − 它 = 换手。
"""
import numpy as np

import alpha

from .data import HS, IS_END, OOS_START, START


class Evaluator:
    def __init__(self, P):
        self.P = P
        self.M = P.U & P.buy_ok
        alpha.set_ctx(groups=P.N, flags=0)
        self.yr = {h: self.rank(P.y(h)) for h in HS}
        self.ye5 = P.y(5) - np.nanmean(np.where(self.M, P.y(5), np.nan), axis=1, keepdims=True)
        self.size_r = self.rank(P.size)
        self.periods = {"样本内": P.is_rows, "样本外": P.oos_rows}
        self.is_years = sorted(set(P.years[P.is_rows]))
        G = int(P.ind.max()) + 1
        self.G = G
        self.gidx = (np.arange(P.T)[:, None] * G + P.ind[None, :])
        self.s_dm = self._ind_demean(self.size_r)

    # ---------- 基础 ----------
    def rank(self, x):
        """股票池（能买）里每天截面排名百分位，其余为空。"""
        P = self.P
        x = np.where(self.M & np.isfinite(x), x, np.nan)
        alpha.set_ctx(groups=P.N, flags=0)
        r = P.from_sm(alpha.CC_RANK(P.to_sm(x)))
        r[~np.isfinite(x)] = np.nan
        return r

    def _ind_demean(self, x):
        P, G = self.P, self.G
        m = np.isfinite(x)
        idx = self.gidx[m]
        s = np.bincount(idx, weights=x[m], minlength=P.T * G)
        n = np.bincount(idx, minlength=P.T * G)
        mean = (s / np.maximum(n, 1)).reshape(P.T, G)
        out = np.full(x.shape, np.nan)
        out[m] = x[m] - mean.ravel()[idx]
        return out

    def neutral(self, fr):
        f = self._ind_demean(fr)
        s = np.where(np.isfinite(f), self.s_dm, np.nan)
        b = np.nansum(f * s, axis=1) / np.maximum(np.nansum(s * s, axis=1), EPS_)
        return f - b[:, None] * s

    @staticmethod
    def row_corr(a, b):
        m = np.isfinite(a) & np.isfinite(b)
        n = m.sum(axis=1)
        a = np.where(m, a, 0.0)
        b = np.where(m, b, 0.0)
        nn = np.maximum(n, 1)
        a = np.where(m, a - (a.sum(axis=1) / nn)[:, None], 0.0)
        b = np.where(m, b - (b.sum(axis=1) / nn)[:, None], 0.0)
        den = np.sqrt((a * a).sum(axis=1) * (b * b).sum(axis=1))
        return np.where((den > 0) & (n >= 100), (a * b).sum(axis=1) / np.where(den > 0, den, 1), np.nan)

    @staticmethod
    def ic_stat(ic, rows, h):
        x = ic[rows & np.isfinite(ic)]
        if len(x) < 20:
            return np.nan, np.nan, np.nan
        xs = x[::h]
        t = xs.mean() / xs.std(ddof=1) * np.sqrt(len(xs)) if len(xs) > 2 and xs.std() > 0 else np.nan
        return x.mean(), t, x.mean() / x.std() if x.std() > 0 else np.nan

    def deciles(self, fr):
        P = self.P
        m = np.isfinite(fr) & np.isfinite(self.ye5)
        g = np.minimum(np.floor(np.where(m, fr, 0) * 10), 9).astype(np.int64)
        idx = (np.arange(P.T)[:, None] * 10 + g)[m]
        s = np.bincount(idx, weights=self.ye5[m], minlength=P.T * 10).reshape(P.T, 10)
        n = np.bincount(idx, minlength=P.T * 10).reshape(P.T, 10)
        return np.where(n >= 10, s / np.maximum(n, 1), np.nan)

    # ---------- 一个因子的体检报告 ----------
    def report(self, x):
        P = self.P
        x = np.where(np.isfinite(x), x, np.nan)
        cov = np.isfinite(np.where(self.M, x, np.nan)).sum() / max(self.M.sum(), 1)
        out = {"覆盖": cov}
        if cov < 0.5:
            return out, None
        fr = self.rank(x)
        ics = {}
        for h in HS:
            ic = self.row_corr(fr, self.yr[h])
            ics[h] = ic
            for pn, rows in self.periods.items():
                m_, t_, ir = self.ic_stat(ic, rows, h)
                out[f"IC{h}_{pn}"], out[f"t{h}_{pn}"] = m_, t_
                if h == 5:
                    out[f"ICIR5_{pn}"] = ir
        sgn = np.sign(out["IC5_样本内"]) if np.isfinite(out["IC5_样本内"]) else 1.0
        yy = [np.nanmean(ics[5][(P.years == y) & np.isfinite(ics[5])]) for y in self.is_years]
        out["逐年同向"] = int(sum(1 for v in yy if np.sign(v) == sgn))
        out["逐年IC"] = " ".join(f"{v:+.3f}" for v in yy)
        nz = self.rank(self.neutral(fr))
        icn = self.row_corr(nz, self.yr[5])
        for pn, rows in self.periods.items():
            m_, t_, _ = self.ic_stat(icn, rows, 5)
            out[f"中性IC5_{pn}"], out[f"中性t5_{pn}"] = m_, t_
        dec = self.deciles(fr)
        if sgn < 0:
            dec = dec[:, ::-1]
        for pn, rows in self.periods.items():
            gm = np.nanmean(dec[rows], axis=0)
            out[f"好组5_{pn}"], out[f"差组5_{pn}"] = gm[9], gm[0]
            k = np.isfinite(gm)
            out[f"单调_{pn}"] = np.corrcoef(np.arange(10)[k], gm[k])[0, 1] if k.sum() >= 5 else np.nan
            for i in range(10):
                out[f"组{i + 1}_{pn}"] = gm[i]
        top = (fr >= 0.9) if sgn > 0 else (fr <= 0.1)
        rows = np.where(P.is_rows)[0][::5]
        rows = rows[rows + 5 < P.T]
        keep = (top[rows] & top[rows + 5]).sum(axis=1) / np.maximum(top[rows].sum(axis=1), 1)
        out["好组5日换手"] = 1 - np.nanmean(keep)
        return out, fr


EPS_ = 1e-12
