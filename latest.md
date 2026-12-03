# 部署 8451342f · 2026-12-03 17:16:06 · failure

提交：日总结：收在最低 / 最高按当天振幅的 15% 内判断，换手很高也算放量；尾盘半小时大跌大涨也写出来

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

## 部署输出

```
.................F............................                           [100%]
=================================== FAILURES ===================================
___________________________ test_stock_daily_summary ___________________________

    def test_stock_daily_summary():
        """个股日总结：急涨后放量滞涨、高位放量长阴（类似用户给的例子），分条写出原因、业绩、抛压、技术位和结论。"""
        import numpy as np
        import pandas as pd
        from app import summary
        days = [x.strftime("%Y-%m-%d") for x in pd.bdate_range("2026-06-01", periods=120)]
        c = [23.0 + 0.05 * np.sin(i) for i in range(109)] + [23.0]
        amt = [3.0] * 110
        for k, (g, a) in enumerate([(20, 8), (4, 8), (5, 9), (-2, 7), (3, 8), (1, 7), (20, 10), (5.9, 13.2), (2.1, 13.5), (-7.4, 12.7)]):
            c.append(round(c[-1] * (1 + g / 100), 2)); amt.append(a)
        bars = []
        for i, (dd, x) in enumerate(zip(days, c)):
            pc = c[i - 1] if i else x
            o = x if i < 110 else (round(pc * 0.962, 2) if i == 119 else round(pc * 1.01, 2))
            h = max(o, x) * (1.0 if i in (110, 116) else 1.005 if i != 118 else 1.036)
            lo = min(o, x) * (0.995 if i != 119 else 0.9915)
            bars.append([dd, o, round(h, 2), round(lo, 2), x, amt[i]])
        turn = {dd: (5.0 if i < 110 else 12.0) for i, dd in enumerate(days)}
        turn[days[117]], turn[days[118]], turn[days[119]] = 20.0, 21.0, 19.0
        d = {"symbol": "688999.SH", "name": "测试股份", "chg": -7.4, "bars": bars, "chip": {"winner": 91.0, "avg_cost": 26.1},
             "position": {"pos60": 80}, "levels": {"resist": [{"price": 40.5, "name": "60日最高"}], "support": [{"price": 32.5, "name": "10日线"}]},
             "context": {"lim": 0.2, "turn": turn, "idx_name": "科创50", "idx_hist": {days[116]: 15.0}, "vr": 1.3, "kind": "大跌",
                         "intraday": {"open": bars[-1][1], "high": bars[-1][1], "low": bars[-1][3], "close": c[-1], "t_high": "09:30", "t_low": "14:57",
                                      "above_prev": False, "below_prev": True, "last30_rank": 2, "last30_share": 18.0, "last30_chg": -3.2,
                                      "first30_chg": -4.0, "close_at_low": True, "close_at_high": False},
                         "fund": {"period": "2026年三季报", "eps": 0.08, "np": 30813500, "np_yoy": -45.55, "pe": 320, "mcap": 140},
                         "concepts": [{"code": "BK1", "name": "先进封装", "reason": "公司提供先进封装检测设备", "chg": -3.0, "tracked": False}],
                         "holders": [{"date": "2026-09-20", "start": "2026-09-10", "holder": "某创投", "dir": "减持", "num": 400, "price": 31.0, "after_ratio": 5.0}],
                         "lifts": [], "anns_recent": [{"date": "2026-11-10", "title": "关于向特定对象发行股票申请获得上海证券交易所审核通过的公告"}]}}
        S = summary.build(d)
        titles = [x["title"] for x in S["sections"]]
        assert titles[0].startswith("两周涨了") and "获利盘太重" in titles[0], titles
        assert "前两天已经出现放量滞涨，今天是兑现" in titles, titles
        assert "业绩撑不住这个价格" in titles and "头上还压着潜在的抛压" in titles, titles
        txt = " ".join(p for x in S["sections"] for p in x["points"])
>       assert "2 个20cm 涨停" in txt and "科创50涨了 15.0%" in txt and "全天一次都没回到昨天收盘" in txt and "砸到全天最低附近收盘" in txt
E       AssertionError: assert ('2 个20cm 涨停' in '10/30 收盘 23.00，到 11/12 盘中最高 41.32，9 个交易日涨了约 80%，中间有 2 个20cm 涨停（11/02、11/10）。 11/10 那个涨停当天科创50涨了 15.0%，借了大盘行情的势。 按估算的筹...创投 09/10~09/20 减持 400 万股，均价 31.00 元，减持后持股约 5.00%。 现在股价比他们减持的价格还高，市场会担心有新的减持计划。 11/10 公告：关于向特定对象发行股票申请获得上海证券交易所审核通过的公告。' and '科创50涨了 15.0%' in '10/30 收盘 23.00，到 11/12 盘中最高 41.32，9 个交易日涨了约 80%，中间有 2 个20cm 涨停（11/02、11/10）。 11/10 那个涨停当天科创50涨了 15.0%，借了大盘行情的势。 按估算的筹...创投 09/10~09/20 减持 400 万股，均价 31.00 元，减持后持股约 5.00%。 现在股价比他们减持的价格还高，市场会担心有新的减持计划。 11/10 公告：关于向特定对象发行股票申请获得上海证券交易所审核通过的公告。' and '全天一次都没回到昨天收盘' in '10/30 收盘 23.00，到 11/12 盘中最高 41.32，9 个交易日涨了约 80%，中间有 2 个20cm 涨停（11/02、11/10）。 11/10 那个涨停当天科创50涨了 15.0%，借了大盘行情的势。 按估算的筹...创投 09/10~09/20 减持 400 万股，均价 31.00 元，减持后持股约 5.00%。 现在股价比他们减持的价格还高，市场会担心有新的减持计划。 11/10 公告：关于向特定对象发行股票申请获得上海证券交易所审核通过的公告。' and '砸到全天最低附近收盘' in '10/30 收盘 23.00，到 11/12 盘中最高 41.32，9 个交易日涨了约 80%，中间有 2 个20cm 涨停（11/02、11/10）。 11/10 那个涨停当天科创50涨了 15.0%，借了大盘行情的势。 按估算的筹...创投 09/10~09/20 减持 400 万股，均价 31.00 元，减持后持股约 5.00%。 现在股价比他们减持的价格还高，市场会担心有新的减持计划。 11/10 公告：关于向特定对象发行股票申请获得上海证券交易所审核通过的公告。')

tests/test_app.py:531: AssertionError
=============================== warnings summary ===============================
../../../../../opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

tests/test_app.py: 17 warnings
tests/test_quant.py: 10 warnings
tests/test_sources.py: 1 warning
  /home/runner/work/tsignal/tsignal/app/main.py:35: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    @app.on_event("startup")

tests/test_app.py: 17 warnings
tests/test_quant.py: 10 warnings
tests/test_sources.py: 1 warning
  /opt/hostedtoolcache/Python/3.12.16/x64/lib/python3.12/site-packages/fastapi/applications.py:5039: DeprecationWarning: 
          on_event is deprecated, use lifespan event handlers instead.
  
          Read more about it in the
          [FastAPI docs for Lifespan Events](https://fastapi.tiangolo.com/advanced/events/).
          
    return self.router.on_event(event_type)  # ty: ignore[deprecated]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
=========================== short test summary info ============================
FAILED tests/test_app.py::test_stock_daily_summary - AssertionError: assert ('2 个20cm 涨停' in '10/30 收盘 23.00，到 11/12 盘中最高 41.32，9 个交易日涨了约 80%，中间有 2 个20cm 涨停（11/02、11/10）。 11/10 那个涨停当天科创50涨了 15.0%，借了大盘行情的势。 按估算的筹...创投 09/10~09/20 减持 400 万股，均价 31.00 元，减持后持股约 5.00%。 现在股价比他们减持的价格还高，市场会担心有新的减持计划。 11/10 公告：关于向特定对象发行股票申请获得上海证券交易所审核通过的公告。' and '科创50涨了 15.0%' in '10/30 收盘 23.00，到 11/12 盘中最高 41.32，9 个交易日涨了约 80%，中间有 2 个20cm 涨停（11/02、11/10）。 11/10 那个涨停当天科创50涨了 15.0%，借了大盘行情的势。 按估算的筹...创投 09/10~09/20 减持 400 万股，均价 31.00 元，减持后持股约 5.00%。 现在股价比他们减持的价格还高，市场会担心有新的减持计划。 11/10 公告：关于向特定对象发行股票申请获得上海证券交易所审核通过的公告。' and '全天一次都没回到昨天收盘' in '10/30 收盘 23.00，到 11/12 盘中最高 41.32，9 个交易日涨了约 80%，中间有 2 个20cm 涨停（11/02、11/10）。 11/10 那个涨停当天科创50涨了 15.0%，借了大盘行情的势。 按估算的筹...创投 09/10~09/20 减持 400 万股，均价 31.00 元，减持后持股约 5.00%。 现在股价比他们减持的价格还高，市场会担心有新的减持计划。 11/10 公告：关于向特定对象发行股票申请获得上海证券交易所审核通过的公告。' and '砸到全天最低附近收盘' in '10/30 收盘 23.00，到 11/12 盘中最高 41.32，9 个交易日涨了约 80%，中间有 2 个20cm 涨停（11/02、11/10）。 11/10 那个涨停当天科创50涨了 15.0%，借了大盘行情的势。 按估算的筹...创投 09/10~09/20 减持 400 万股，均价 31.00 元，减持后持股约 5.00%。 现在股价比他们减持的价格还高，市场会担心有新的减持计划。 11/10 公告：关于向特定对象发行股票申请获得上海证券交易所审核通过的公告。')
1 failed, 45 passed, 57 warnings in 79.48s (0:01:19)
```
（取不到服务器状态）
