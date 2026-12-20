"""线上因子公式（2026-12-20，从 research/factorlab/library.py 原样复制，保证和研究里的算法一致；改公式要两边一起改）。
每个因子 = (名字, 来源, 说明, 计算函数)。计算函数拿面板（app/factors.FxPanel），返回 T×N 数组（t 日收盘能算出来的值）。
线上只用 app/models/fx_model.json 里列的那些。

来源：
- 自建：exp_factors.py 里的 26 个
- 本站研究：之前检验过的说法（量价图、养家、擒拿术、分时）改成连续的数
- Alpha158：微软 Qlib 的 Alpha158 特征集（按 qlib/contrib/data/handler.py 的公式复刻；成交量用成交额，VWAP 用四价均值）
- Alpha191：国泰君安《基于短周期价量特征的多因子选股体系》191 个因子，公式代码来自 py-alpha-lib（BSD-2，vendor/gtja191.py）；
  第 30 个要用 Fama-French 三因子，没做；用到“大盘”的用股票池等权指数代替
"""
import numpy as np
import pandas as pd

import alpha



def shift(a, k):
    out = np.full(a.shape, np.nan, dtype=np.float64)
    if k > 0:
        out[k:] = a[:-k]
    elif k < 0:
        out[:k] = a[-k:]
    else:
        out[:] = a
    return out

EPS = 1e-12


def _roll(a, n, how, minp=None):
    r = pd.DataFrame(a).rolling(n, min_periods=minp or n)
    return getattr(r, how)().to_numpy()


class Ctx:
    """py-alpha-lib 的运行环境：按股票分组（groups = 股票数），窗口里跳过空值（停牌）。"""
    _seq = {}

    def __init__(self, P):
        self.P = P
        alpha.set_ctx(groups=P.N, flags=alpha.FLAG_SKIP_NAN)
        if id(P) not in Ctx._seq:
            Ctx._seq.clear()
            Ctx._seq[id(P)] = np.tile(np.arange(1, P.T + 1, dtype=np.float64), P.N)
        self.seq = Ctx._seq[id(P)]


# ---------------- 自建 ----------------
def _own():
    F = []

    def add(name, desc, fn):
        F.append((f"own_{name}", "自建", desc, fn))

    def r(P):
        x = P.close / shift(P.close, 1) - 1
        return np.clip(np.where(np.isfinite(x), x, np.nan), -0.3, 0.3)

    def mkt_r(P):
        x = np.where(P.U, r(P), np.nan)
        return np.nanmean(x, axis=1)

    add("ret1", "1 日涨幅", r)
    add("ret5", "5 日涨幅", lambda P: P.close / shift(P.close, 5) - 1)
    add("ret20", "20 日涨幅", lambda P: P.close / shift(P.close, 20) - 1)
    add("mom", "中期动量（20–120 日前）", lambda P: shift(P.close, 20) / shift(P.close, 120) - 1)
    add("vol20", "20 日波动率", lambda P: _roll(r(P), 20, "std", 15))
    add("ivol20", "20 日特质波动（扣掉大盘）", lambda P: _roll(r(P) - mkt_r(P)[:, None], 20, "std", 15))
    add("max20", "20 日最大单日涨幅", lambda P: _roll(r(P), 20, "max", 15))
    add("skew20", "20 日收益偏度", lambda P: _roll(r(P), 20, "skew", 15))
    add("to20", "20 日平均换手", lambda P: _roll(P.to, 20, "mean", 15))
    add("to_ratio", "换手放大（5 日 ÷ 60 日）", lambda P: _roll(P.to, 5, "mean", 4) / _roll(P.to, 60, "mean", 40))
    add("to_std", "换手波动（20 日标准差 ÷ 均值）", lambda P: _roll(P.to, 20, "std", 15) / _roll(P.to, 20, "mean", 15))
    add("amihud", "非流动性（|涨跌| ÷ 成交额）", lambda P: np.log(_roll(np.abs(r(P)) / P.amt * 1e8, 20, "mean", 15) + 1e-6))
    add("size", "流通市值（对数）", lambda P: P.size)
    add("pvcorr", "收盘价和换手的 20 日相关", lambda P: pd.DataFrame(P.close).rolling(20, min_periods=15).corr(pd.DataFrame(P.to)).to_numpy())
    add("rvcorr", "涨跌和换手的 20 日相关", lambda P: pd.DataFrame(r(P)).rolling(20, min_periods=15).corr(pd.DataFrame(P.to)).to_numpy())
    add("pos60", "60 日区间位置", lambda P: (P.close - _roll(P.low, 60, "min", 40)) / (_roll(P.high, 60, "max", 40) - _roll(P.low, 60, "min", 40)))
    add("ma20", "偏离 20 日线", lambda P: P.close / _roll(P.close, 20, "mean", 20) - 1)
    add("hi250", "离一年最高点", lambda P: P.close / _roll(P.close, 250, "max", 120) - 1)
    add("amp20", "20 日平均振幅", lambda P: _roll((P.high - P.low) / shift(P.close, 1), 20, "mean", 15))
    add("ushadow", "20 日平均上影线", lambda P: _roll((P.high - np.maximum(P.open, P.close)) / shift(P.close, 1), 20, "mean", 15))
    add("lshadow", "20 日平均下影线", lambda P: _roll((np.minimum(P.open, P.close) - P.low) / shift(P.close, 1), 20, "mean", 15))
    add("intra20", "20 日平均日内涨幅（开→收）", lambda P: _roll(P.close / P.open - 1, 20, "mean", 15))
    add("night20", "20 日平均隔夜涨幅（昨收→开）", lambda P: _roll(P.open / shift(P.close, 1) - 1, 20, "mean", 15))

    def clpos(P):
        rng = P.high - P.low
        return _roll(np.where(rng > 0, (P.close - P.low) / np.where(rng > 0, rng, 1), 0.5), 20, "mean", 15)
    add("clpos20", "收盘在日内位置（20 日平均）", clpos)
    add("zt20", "20 日涨停次数", lambda P: _roll(P.upc.astype(float), 20, "sum", 20))
    add("zb20", "20 日炸板次数", lambda P: _roll((P.uph & ~P.upc).astype(float), 20, "sum", 20))
    return F


# ---------------- 本站研究改写 ----------------
def _site():
    F = []

    def add(name, desc, fn):
        F.append((f"site_{name}", "本站研究", desc, fn))

    def amt_ratio(P, a, b):
        return _roll(P.amt, a, "mean", max(1, a - 1)) / _roll(P.amt, b, "mean", int(b * 0.7))

    add("vp_top", "放量拉升末端：20 日涨幅 × 近 5 日 / 60 日成交额（量价图）",
        lambda P: (P.close / shift(P.close, 20) - 1) * amt_ratio(P, 5, 60))
    add("vp_highvol", "高位天量：今天成交额 / 60 日均额 × 收盘离 60 日高点的接近程度（量价图）",
        lambda P: P.amt / _roll(P.amt, 60, "mean", 40) * (P.close / _roll(P.high, 60, "max", 40)))
    add("zt_shrink", "缩量涨停：涨停当天 近 5 日均额 / 今天成交额（越大越缩量；养家“卖在一致”）",
        lambda P: np.where(P.upc, _roll(P.amt, 5, "mean", 4) / P.amt, 0.0))
    add("gap", "高开幅度（分时卖出法则）", lambda P: P.open / shift(P.close, 1) - 1)
    add("fish", "冲高回落放量：上影线占振幅 × 今天成交额 / 20 日均额（钓鱼波的日线近似）",
        lambda P: (P.high - P.close) / np.maximum(P.high - P.low, EPS) * P.amt / _roll(P.amt, 20, "mean", 15))
    add("low_vol_up", "低位放量：(1 − 60 日区间位置) × 5 日 / 60 日成交额（底部放量）",
        lambda P: (1 - (P.close - _roll(P.low, 60, "min", 40)) / (_roll(P.high, 60, "max", 40) - _roll(P.low, 60, "min", 40) + EPS)) * amt_ratio(P, 5, 60))
    add("dbl_zt", "近 3 天连续涨停天数（双涨停）",
        lambda P: P.upc.astype(float) * (1 + shift(P.upc.astype(float), 1) * (1 + shift(P.upc.astype(float), 2))))
    add("break_ma5", "收盘在 5 日线下方的幅度（破 5 日线）", lambda P: P.close / _roll(P.close, 5, "mean", 5) - 1)
    return F


# ---------------- Qlib Alpha158 ----------------
def _a158():
    F = []

    def add(name, desc, fn):
        F.append((f"a158_{name}", "Alpha158", desc, fn))

    def sm(P):
        return P.sm("open"), P.sm("high"), P.sm("low"), P.sm("close"), P.sm("amt"), P.sm("vwap")

    def kb(fn):
        return lambda P: P.from_sm(fn(*sm(P)))

    add("KMID", "(收 − 开) / 开", kb(lambda O, H, L, C, V, W: (C - O) / O))
    add("KLEN", "(高 − 低) / 开", kb(lambda O, H, L, C, V, W: (H - L) / O))
    add("KMID2", "(收 − 开) / (高 − 低)", kb(lambda O, H, L, C, V, W: (C - O) / (H - L + EPS)))
    add("KUP", "上影线 / 开", kb(lambda O, H, L, C, V, W: (H - np.maximum(O, C)) / O))
    add("KUP2", "上影线 / 振幅", kb(lambda O, H, L, C, V, W: (H - np.maximum(O, C)) / (H - L + EPS)))
    add("KLOW", "下影线 / 开", kb(lambda O, H, L, C, V, W: (np.minimum(O, C) - L) / O))
    add("KLOW2", "下影线 / 振幅", kb(lambda O, H, L, C, V, W: (np.minimum(O, C) - L) / (H - L + EPS)))
    add("KSFT", "(2收 − 高 − 低) / 开", kb(lambda O, H, L, C, V, W: (2 * C - H - L) / O))
    add("KSFT2", "(2收 − 高 − 低) / 振幅", kb(lambda O, H, L, C, V, W: (2 * C - H - L) / (H - L + EPS)))
    add("OPEN0", "开 / 收", kb(lambda O, H, L, C, V, W: O / C))
    add("HIGH0", "高 / 收", kb(lambda O, H, L, C, V, W: H / C))
    add("LOW0", "低 / 收", kb(lambda O, H, L, C, V, W: L / C))
    add("VWAP0", "均价 / 收（四价均值近似）", kb(lambda O, H, L, C, V, W: W / C))

    def win(fn):
        def f(P, d):
            ctx = Ctx(P)
            O, H, L, C, V, W = sm(P)
            return P.from_sm(fn(ctx, O, H, L, C, V, d))
        return f

    def ref(x, k):
        return alpha.REF(x, k)

    def greater0(x):
        return np.maximum(x, 0)

    ops = {
        "ROC": ("d 天前收盘 / 收", lambda c, O, H, L, C, V, d: ref(C, d) / C),
        "MA": ("d 日均价 / 收", lambda c, O, H, L, C, V, d: alpha.MA(C, d) / C),
        "STD": ("d 日价格标准差 / 收", lambda c, O, H, L, C, V, d: alpha.STDDEV(C, d) / C),
        "BETA": ("d 日价格斜率 / 收", lambda c, O, H, L, C, V, d: alpha.SLOPE(C, d) / C),
        "RSQR": ("d 日价格对时间回归的 R²", lambda c, O, H, L, C, V, d: alpha.CORR2(C, c.seq, d) ** 2),
        "RESI": ("d 日价格对时间回归的残差 / 收", lambda c, O, H, L, C, V, d: alpha.REGRESI(C, c.seq, d) / C),
        "MAX": ("d 日最高 / 收", lambda c, O, H, L, C, V, d: alpha.HHV(H, d) / C),
        "MIN": ("d 日最低 / 收", lambda c, O, H, L, C, V, d: alpha.LLV(L, d) / C),
        "QTLU": ("d 日收盘 80% 分位 / 收", lambda c, O, H, L, C, V, d: alpha.QUANTILE(C, d, 0.8) / C),
        "QTLD": ("d 日收盘 20% 分位 / 收", lambda c, O, H, L, C, V, d: alpha.QUANTILE(C, d, 0.2) / C),
        "RANK": ("收盘在 d 日里的分位", lambda c, O, H, L, C, V, d: alpha.RANK(C, d) / d),
        "RSV": ("(收 − d 日最低) / (d 日最高 − 最低)", lambda c, O, H, L, C, V, d: (C - alpha.LLV(L, d)) / (alpha.HHV(H, d) - alpha.LLV(L, d) + EPS)),
        "IMAX": ("d 日最高点在几天前", lambda c, O, H, L, C, V, d: alpha.HHVBARS(H, d) / d),
        "IMIN": ("d 日最低点在几天前", lambda c, O, H, L, C, V, d: alpha.LLVBARS(L, d) / d),
        "IMXD": ("最高点和最低点相隔", lambda c, O, H, L, C, V, d: (alpha.LLVBARS(L, d) - alpha.HHVBARS(H, d)) / d),
        "CORR": ("价格和对数成交额 d 日相关", lambda c, O, H, L, C, V, d: alpha.CORR2(C, np.log(V + 1), d)),
        "CORD": ("涨跌和成交额变化 d 日相关", lambda c, O, H, L, C, V, d: alpha.CORR2(C / ref(C, 1), np.log(V / ref(V, 1) + 1), d)),
        "CNTP": ("d 日上涨天数比例", lambda c, O, H, L, C, V, d: alpha.MA((C > ref(C, 1)).astype(float), d)),
        "CNTN": ("d 日下跌天数比例", lambda c, O, H, L, C, V, d: alpha.MA((C < ref(C, 1)).astype(float), d)),
        "CNTD": ("上涨减下跌天数比例", lambda c, O, H, L, C, V, d: alpha.MA((C > ref(C, 1)).astype(float), d) - alpha.MA((C < ref(C, 1)).astype(float), d)),
        "SUMP": ("d 日涨幅合计占比（类 RSI）", lambda c, O, H, L, C, V, d: alpha.SUM(greater0(C - ref(C, 1)), d) / (alpha.SUM(np.abs(C - ref(C, 1)), d) + EPS)),
        "SUMN": ("d 日跌幅合计占比", lambda c, O, H, L, C, V, d: alpha.SUM(greater0(ref(C, 1) - C), d) / (alpha.SUM(np.abs(C - ref(C, 1)), d) + EPS)),
        "SUMD": ("涨幅占比 − 跌幅占比", lambda c, O, H, L, C, V, d: (alpha.SUM(greater0(C - ref(C, 1)), d) - alpha.SUM(greater0(ref(C, 1) - C), d)) / (alpha.SUM(np.abs(C - ref(C, 1)), d) + EPS)),
        "VMA": ("d 日均成交额 / 今天", lambda c, O, H, L, C, V, d: alpha.MA(V, d) / (V + EPS)),
        "VSTD": ("d 日成交额标准差 / 今天", lambda c, O, H, L, C, V, d: alpha.STDDEV(V, d) / (V + EPS)),
        "WVMA": ("按成交额加权的波动的离散度", lambda c, O, H, L, C, V, d: alpha.STDDEV(np.abs(C / ref(C, 1) - 1) * V, d) / (alpha.MA(np.abs(C / ref(C, 1) - 1) * V, d) + EPS)),
        "VSUMP": ("成交额增加合计占比", lambda c, O, H, L, C, V, d: alpha.SUM(greater0(V - ref(V, 1)), d) / (alpha.SUM(np.abs(V - ref(V, 1)), d) + EPS)),
        "VSUMN": ("成交额减少合计占比", lambda c, O, H, L, C, V, d: alpha.SUM(greater0(ref(V, 1) - V), d) / (alpha.SUM(np.abs(V - ref(V, 1)), d) + EPS)),
        "VSUMD": ("成交额增加 − 减少占比", lambda c, O, H, L, C, V, d: (alpha.SUM(greater0(V - ref(V, 1)), d) - alpha.SUM(greater0(ref(V, 1) - V), d)) / (alpha.SUM(np.abs(V - ref(V, 1)), d) + EPS)),
    }
    for op, (desc, fn) in ops.items():
        for d in (5, 10, 20, 30, 60):
            f = win(fn)
            add(f"{op}{d}", desc.replace("d 日", f"{d} 日").replace("d 天", f"{d} 天"), (lambda f, d: lambda P: f(P, d))(f, d))
    return F


# ---------------- 国泰君安 Alpha191 ----------------
_CTX = {}


def _gtja_ctx(P):
    if id(P) in _CTX:
        return _CTX[id(P)]
    from alpha.context import Context, ExecContext
    ctx = ExecContext.__new__(ExecContext)
    ctx.algo_ctx = Context(groups=P.N, flags=alpha.FLAG_SKIP_NAN)
    ctx.algo_ctx.apply()
    ctx.OPEN, ctx.HIGH, ctx.LOW, ctx.CLOSE = P.sm("open"), P.sm("high"), P.sm("low"), P.sm("close")
    ctx.VOLUME, ctx.VWAP = P.sm("amt"), P.sm("vwap")
    ctx.RETURNS = ctx.CLOSE / alpha.REF(ctx.CLOSE, 1) - 1
    ctx.RET = ctx.RETURNS
    bc, bo = P.bench()
    ctx.BANCHMARKINDEXCLOSE = np.tile(bc, P.N)
    ctx.BANCHMARKINDEXOPEN = np.tile(bo, P.N)
    ctx.DTM = ctx._calc_DTM()
    ctx.DBM = ctx._calc_DBM()
    ctx.TR = ctx._calc_TR()
    ctx.HD = ctx.HIGH - alpha.REF(ctx.HIGH, 1)
    ctx.LD = ctx.LOW - alpha.REF(ctx.LOW, 1)
    ctx._SEQUENCE = np.tile(np.arange(1, P.T + 1, dtype=np.float64), P.N)
    _CTX.clear()
    _CTX[id(P)] = ctx
    return ctx


def _g191():
    from .vendor import gtja191 as G
    import inspect
    F = []
    for i in range(1, 192):
        if i == 30:
            continue
        fn = getattr(G, f"alpha_{i:03d}", None)
        if fn is None:
            continue
        src = inspect.getsource(fn).splitlines()
        formula = ""
        lines = inspect.getsourcelines(G)[0]
        start = inspect.getsourcelines(fn)[1] - 1
        if start > 0 and lines[start - 1].startswith("#"):
            formula = lines[start - 1][1:].strip()

        def calc(P, fn=fn):
            ctx = _gtja_ctx(P)
            ctx.algo_ctx.apply()
            v = np.asarray(fn(ctx), dtype=np.float64)
            if v.shape != (P.N * P.T,):
                raise ValueError(f"形状不对 {v.shape}")
            return P.from_sm(v)
        F.append((f"g191_{i:03d}", "Alpha191", formula[:200] or "".join(src[:1]), calc))
    return F


def all_factors():
    return _own() + _site() + _a158() + _g191()
