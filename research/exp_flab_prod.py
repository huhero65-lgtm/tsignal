"""线上因子打分用的模型（2026-12-18）：在 4.38 入选的 67 个因子里，去掉依赖价格绝对水平的（每只股票价格乘一个常数后排名会变，
线上复权基准和研究数据不同，这类因子会算偏），剩下的重训 LightGBM，核对样本外效果，导出到 app/models/。

  python research/exp_flab_prod.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from factorlab import combine, data, evaluate  # noqa: E402

OUT = Path(__file__).parent / "results"
APP = Path(__file__).resolve().parents[1] / "app" / "models"
DAILY = data.CACHE / "daily"


def main():
    f = pd.read_csv(OUT / "flab_factors.csv")
    inv = pd.read_csv(data.CACHE / "inv.csv")
    kept = list(f[f["关5入选"]]["因子"])
    ok = set(inv[inv["缩放不变"] >= 0.99]["因子"])
    feats = [k for k in kept if k in ok]
    signs = {k: float(np.sign(v)) for k, v in zip(f["因子"], f["IC5_样本内"])}
    desc = dict(zip(f["因子"], f["说明"]))
    print(f"67 个里对价格水平不敏感的 {len(feats)} 个；去掉：", [k for k in kept if k not in ok], flush=True)
    P = data.Panel()
    E = evaluate.Evaluator(P)
    rows = np.load(data.CACHE / "rows.npy")
    B = combine.Book(P, E, rows)
    load = lambda k: np.load(DAILY / f"{k}.npy", mmap_mode="r")[rows]  # noqa: E731
    res = []
    for name, fs in (("67 个", kept), (f"去掉价格水平类 {len(feats)} 个", feats)):
        ew = combine.equal_weight(load, fs, signs)
        s, imp = combine.lgbm(load, fs, B)
        for sn, sc in (("等权", ew), ("LightGBM", s)):
            ic = B.ic(sc)
            sm = combine.summarize(B.portfolios(sc))
            res.append({"因子": name, "合成": sn, **{k: ic[k] for k in ("IC5_样本内", "IC5_样本外", "t5_样本外")},
                        "最低组5日_样本外": ic["组1_样本外"], "最高组5日_样本外": ic["组10_样本外"],
                        "避雷超额_样本外": sm.get("避雷(剔最低20%)超额_样本外"), "避雷信息比_样本外": sm.get("避雷(剔最低20%)信息比_样本外"),
                        "最低10%超额_样本外": sm.get("最低10%超额_样本外")})
            print(res[-1], flush=True)
    pd.DataFrame(res).to_csv(OUT / "flab_prod_check.csv", index=False, float_format="%.5f")
    # 导出：用全部样本内（2016–2021）训练的线上模型，轮数取验证集上的最佳轮数
    import lightgbm as lgb
    y = E.yr[5][rows]
    d = P.dates[rows]
    tr = (d >= data.START) & (d <= "2020-12-31")
    va = (d >= "2021-01-01") & (d <= data.IS_END)
    m = B.M & np.isfinite(y)

    def mat(sel):
        mm = m & sel[:, None]
        X = np.empty((int(mm.sum()), len(feats)), np.float32)
        for j, k in enumerate(feats):
            X[:, j] = load(k)[mm]
        return X, y[mm].astype(np.float32)
    Xtr, ytr = mat(tr)
    Xva, yva = mat(va)
    params = {"objective": "regression", "learning_rate": 0.05, "num_leaves": 210, "max_depth": 8, "min_data_in_leaf": 500,
              "colsample_bytree": 0.8879, "subsample": 0.8789, "subsample_freq": 1, "lambda_l1": 205.7, "lambda_l2": 580.98,
              "num_threads": 2, "verbose": -1, "seed": 7}
    mdl = lgb.train(params, lgb.Dataset(Xtr, ytr), 1000, valid_sets=[lgb.Dataset(Xva, yva)],
                    callbacks=[lgb.early_stopping(50, verbose=False)])
    APP.mkdir(exist_ok=True)
    mdl.save_model(str(APP / "fx_lgb.txt"), num_iteration=mdl.best_iteration)
    cfg = {"version": "2026-12-18", "features": feats, "signs": {k: signs[k] for k in feats}, "desc": {k: desc[k] for k in feats},
           "train": "2016-01 ~ 2020-12，2021 验证", "rounds": int(mdl.best_iteration),
           "note": "factorlab 4.38 入选因子里对价格水平不敏感的；特征 = 股票池内截面排名（0–1）；标签 = 未来 5 日收益截面排名"}
    (APP / "fx_model.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=1))
    # 线上核对用：研究数据最后两天的打分（股票池内百分位）
    ew_all = np.zeros((2, P.N))
    n_all = np.zeros((2, P.N))
    Xl = np.empty((2 * P.N, len(feats)), np.float32)
    for j, k in enumerate(feats):
        a = np.load(DAILY / f"{k}.npy", mmap_mode="r")[-2:].astype(np.float64)
        x = (a - 0.5) * signs[k]
        ew_all += np.where(np.isfinite(x), x, 0)
        n_all += np.isfinite(x)
        Xl[:, j] = a.ravel()
    ew_all[n_all < len(feats) / 2] = np.nan
    pl = mdl.predict(Xl, num_iteration=mdl.best_iteration).reshape(2, P.N)
    U = P.U[-2:]
    rows_out = []
    for i in range(2):
        e = pd.Series(np.where(U[i], ew_all[i], np.nan)).rank(pct=True)
        g = pd.Series(np.where(U[i] & np.isfinite(ew_all[i]), pl[i], np.nan)).rank(pct=True)
        for j in np.where(U[i])[0]:
            rows_out.append((P.dates[-2 + i], P.syms[j], e[j], g[j]))
    pd.DataFrame(rows_out, columns=["date", "symbol", "ew_pct", "lgb_pct"]).to_csv(data.CACHE / "prod_ref.csv", index=False)
    print("导出好了", APP, mdl.best_iteration)


if __name__ == "__main__":
    main()
