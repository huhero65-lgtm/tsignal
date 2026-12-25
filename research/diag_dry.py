import time, resource
from app import cgrade, health, store
health.mark = lambda *a, **k: None
D = "2026-12-25"
for live in (False, True):
    t = time.time(); m = cgrade.market_now(D, live)
    print("结果", "盘中口径" if live else "收盘口径", {k: round(v, 4) for k, v in m.items()}, f"{time.time() - t:.1f}s", flush=True)
for s in store.universe()[:8]:
    b = store.load_bars(s); b = b[b.date.astype(str) <= D]
    try:
        print("结果", store.name_of(s), len(b), {x: (lambda r: (r[0], round(r[1] * 100, 2)))(cgrade.grade(x, cgrade.stock_feats(b, 50, m))) for x in ("buy", "sell")})
    except ValueError as e:
        print("结果", s, e)
print("结果 内存MB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)
