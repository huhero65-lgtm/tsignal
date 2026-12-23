"""命令行：python -m app.cli <命令>

  serve                 启动网页服务
  close [--no-wait]     15:30 收盘确认：自选股算分、推送、日报、分钟线（systemd 定时器调用）
  auction               9:14 竞价抢筹记录：9:15–9:26 每分钟全市场竞价快照，9:26 算竞价指标
  market                15:35 市场部分：板块日K、量化（热点主线 / 双涨停）结算、板块数据导出、证券列表（不等自选股数据）
  intraday              11:00 / 14:30 盘中预警
  rescore               手动重算（跳过等待，有变化时发更正）
  backup                备份数据库（保留 30 天）
  push-review [日期]     推送当天（或指定日期）的大盘复盘到企业微信群（复盘同步后由 GitHub 工作流调用）
  quant-settle [日期] [--force]  量化交易（热点主线做T版）结算，默认最近一个已收盘的交易日
  quant-tick            盘中到价提醒 + 量化交易撮合 + 底部放量取选股 / 撮合（交易时段每分钟由定时器调用；没事不输出）
  feed-pull             从 Supabase 取回定时任务写的复盘和板块点评（每 5 分钟，18:00–22:00）
  export-sectors        导出跟踪的板块数据（reviews/sectors/watch.json），供 Claude 写板块点评
  create-admin          创建管理员（读环境变量 ADMIN_USERNAME / ADMIN_PASSWORD，已存在则跳过）
  add USER CODE...      给用户加自选（初始化 / 测试用）
  evaluate CODE         重跑某只股票的历史评估
"""
import os
import sys

from . import auth, config, db, jobs, main, market, store


def run(argv):
    main.setup_logging()
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, args = argv[0], argv[1:]
    if cmd == "serve":
        import uvicorn
        uvicorn.run("app.main:app", host=config.S.host, port=config.S.port, proxy_headers=True,
                    forwarded_allow_ips="127.0.0.1", log_level="info")
    elif cmd == "close":
        rid = jobs.run_close(wait="--no-wait" not in args)
        return _exit(rid)
    elif cmd == "auction":
        from . import auction
        return _exit(auction.run())
    elif cmd == "market":
        return _exit(jobs.run_market())
    elif cmd == "intraday":
        return _exit(jobs.run_intraday())
    elif cmd == "rescore":
        return _exit(jobs.run_close(manual=True))
    elif cmd == "quant-tick":
        from . import alerts, quant
        try:
            n = alerts.check()                       # 盘中到价提醒（自选股做T）
            if n:
                print(f"{market.now():%F %T} 到价提醒 {n} 条")
        except Exception as e:      # noqa: BLE001
            print(f"{market.now():%F %T} 到价提醒失败：{type(e).__name__}: {e}")
        try:
            from . import talerts
            k = talerts.scan()                       # 持仓做T提示：新出的提示推给持有人
            if k:
                print(f"{market.now():%F %T} 做T提示 {k} 条")
        except Exception as e:      # noqa: BLE001
            print(f"{market.now():%F %T} 做T提示失败：{type(e).__name__}: {e}")
        try:
            r = quant.tick()
        except Exception as e:      # noqa: BLE001
            print(f"{market.now():%F %T} quant-tick 失败：{type(e).__name__}: {e}")
            return 1
        if r.get("trades"):
            print(f"{market.now():%F %T} quant-tick 成交 {r['trades']} 笔")
        try:
            from . import bvol
            b = bvol.tick()                          # 底部放量：取选股 + 撮合买单 + 破 5 日线卖
            if b.get("trades") or (b.get("pulled") or {}).get("new"):
                print(f"{market.now():%F %T} 底部放量 成交 {b['trades']} 笔，新选股 {(b.get('pulled') or {}).get('new', 0)} 只")
        except Exception as e:      # noqa: BLE001
            print(f"{market.now():%F %T} 底部放量 tick 失败：{type(e).__name__}: {e}")
            return 1
        return 0
    elif cmd == "quant-settle":
        from . import quant
        d = next((a for a in args if not a.startswith("--")), None)
        print(quant.settle(d, force="--force" in args))
        return 0
    elif cmd == "feed-pull":
        return jobs.run_feed_pull()
    elif cmd == "export-sectors":
        return _exit(jobs.run_sector_export())
    elif cmd == "push-review":
        return _exit(jobs.run_review_push(args[0] if args else None))
    elif cmd == "backup":
        print(jobs.backup())
    elif cmd == "create-admin":
        u = os.environ.get("ADMIN_USERNAME", "admin")
        pw = os.environ.get("ADMIN_PASSWORD", "")
        if db.q1("SELECT 1 FROM users WHERE username=?", (u,)):
            print(f"管理员 {u} 已存在，跳过")
            return 0
        if not pw:
            print("需要环境变量 ADMIN_PASSWORD", file=sys.stderr)
            return 2
        auth.create_user(u, os.environ.get("ADMIN_NAME", "管理员"), "admin", pw, must_change=False)
        print(f"已创建管理员 {u}")
    elif cmd == "add":
        user = db.q1("SELECT * FROM users WHERE username=?", (args[0],))
        if not user:
            print("没有这个用户", file=sys.stderr)
            return 2
        for c in args[1:]:
            sym = market.to_symbol(c)
            jobs.add_stock(user["id"], sym)
            print("已加入", sym, store.name_of(sym))
    elif cmd == "evaluate":
        from . import evaluate
        print(evaluate.evaluate(market.to_symbol(args[0])))
    else:
        print(__doc__)
        return 2
    return 0


def _exit(run_id):
    r = db.q1("SELECT status, note FROM run WHERE id=?", (run_id,))
    print(r["status"], r["note"])
    return 1 if r["status"] == "failed" else 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
