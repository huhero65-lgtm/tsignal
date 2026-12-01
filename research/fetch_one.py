"""研究用：单只股票的全部前复权日K（腾讯）、实时行情摘要、最近 320 根 15 分钟线。在 GitHub Actions 上跑。

  python research/fetch_one.py 代码(如 002584.SZ) 输出目录
"""
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import quotes  # noqa: E402
from app.datasource import TencentSource  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_m15_all as M  # noqa: E402


def main(sym, out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    bars, meta = TencentSource().daily(sym, "2010-01-01")
    bars.to_parquet(out / "daily.parquet")
    q = quotes.get([sym]).get(sym) or {}
    b15, qq = M.one(sym)
    pd.DataFrame(b15, columns=["code", "dt", "open", "high", "low", "close", "vol"]).to_parquet(out / "m15.parquet")
    (out / "meta.json").write_text(json.dumps({"meta": meta, "quote": q, "qt": qq}, ensure_ascii=False, default=str))
    print(sym, meta, len(bars), bars.date.min(), bars.date.max(), q)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
