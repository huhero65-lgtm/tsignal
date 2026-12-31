"""定时任务：11:00 / 14:30 盘中预警、15:30 收盘确认、手动重算、备份。每一步写运行记录。"""
import json
import logging
import shutil
import sqlite3
import time
from pathlib import Path

import indicators as ind

from . import board, config, datasource, db, engine, evaluate, feed, health, instruments, market, minutes, params, push, quotes, report, store

log = logging.getLogger("tsignal.jobs")

CLOSE_STEPS = ["交易日检查", "等待数据", "算分与信号", "推送", "排行榜"]
INTRADAY_STEPS = ["交易日检查", "取实时行情", "估算分", "推送"]


BUSY = None


def _busy_path():
    import os
    return os.path.join(os.path.dirname(os.path.abspath(config.S.db_path)), "job.busy")


def busy_on(what):
    """任务在写库 / 推送时写一个标记；部署脚本只在有这个标记时等待，别的时候（比如收盘任务在等数据）照常切换版本。"""
    import os
    try:
        with open(_busy_path(), "w") as f:
            f.write(f"{os.getpid()} {what} {market.now():%H:%M:%S}\n")
    except OSError as e:
        log.info("写忙碌标记失败：%s", e)


def busy_off():
    import os
    try:
        p = _busy_path()
        if os.path.exists(p) and open(p).read().split(" ")[0] == str(os.getpid()):
            os.remove(p)
    except OSError:
        pass


class Run:
    def __init__(self, task, date=None):
        self.date = str(date or market.today())
        self.task = task
        db.ex("UPDATE run SET status='failed', note='任务中途退出', finished=datetime('now','localtime') "
              "WHERE status='running' AND task=? AND started < datetime('now','localtime','-6 hours')", (task,))
        if task in ("close", "market"):     # systemd 同一任务不会并发：还挂着 running 的是被重启（多半是部署切换版本）替下的
            db.ex("UPDATE run SET status='skipped', note='被重新启动的同一任务接替（部署切换版本后用新版本重跑）', "
                  "finished=datetime('now','localtime') WHERE status='running' AND task=? AND date=?", (task, self.date))
        cur = db.ex("INSERT INTO run(date,task,status,started) VALUES(?,?,?,datetime('now','localtime'))",
                    (self.date, task, "running"))
        self.id = cur.lastrowid

    def step(self, name, status, note=""):
        db.ex("INSERT INTO run_step(run_id,step,status,note) VALUES(?,?,?,?) ON CONFLICT(run_id,step) DO UPDATE SET "
              "status=excluded.status, note=excluded.note, ts=datetime('now','localtime')", (self.id, name, status, note))
        log.info("[%s] %s %s %s", self.task, name, status, note)

    def finish(self, status, note=""):
        db.ex("UPDATE run SET status=?, finished=datetime('now','localtime'), note=? WHERE id=?",
              (status, note, self.id))


def _alert(step, reason, affected=()):
    if not params.push_switches().get("failure"):
        return
    try:
        push.send(push.failure_alert(step, reason, affected), retries=1, wait=5)
    except push.PushError as e:
        log.error("失败告警也没发出去：%s", e)


def _has_final_bar(symbol, date):
    bars, meta = datasource.get().daily(symbol, market.prev_trading_day(market.today(), 5))
    if bars.empty:
        return "none"
    last = bars.iloc[-1]
    if str(last["date"]) < date:
        return "none"
    if bool(last["is_live"]):
        return "live"
    return "quote" if (meta or {}).get("today_from_quote") else "final"


def run_close(wait=True, deadline=(19, 0), interval=15 * 60, manual=False):
    """15:30 收盘确认。manual=True 为手动重算：跳过等待，信号有变化时发“更正”。"""
    R = Run("rescore" if manual else "close")
    date = R.date
    try:
        if not market.is_trading_day(market.today()):
            R.step("交易日检查", "skipped", "非交易日")
            R.finish("skipped", "非交易日")
            return R.id
        R.step("交易日检查", "ok")
        try:
            ensure_quant_data()          # 量化持仓股还没补日K的先补上，再一起进 universe
        except Exception:      # noqa: BLE001
            log.exception("量化持仓补日K失败")
        syms = store.universe()
        if not syms:
            R.step("等待数据", "skipped", "没有自选股")
            R.finish("ok", "没有自选股")
            return R.id

        # 等待当天日K到位。到一只先算一只（页面上马上能看到当天K线）；当天停牌 / 没成交的不等。
        live_ok = set()
        missing = list(syms)
        halted = []
        done_early = set()
        from_quote = set()          # 腾讯日K没有今天、用收盘行情补的
        if not manual:
            R.step("等待数据", "running", f"0/{len(syms)}")
            while True:
                status = {}
                for s in missing:
                    try:
                        status[s] = _has_final_bar(s, date)
                    except datasource.SourceError as e:
                        status[s] = "none"
                        last_err = str(e)
                missing = [s for s, v in status.items() if v not in ("final", "quote")]
                from_quote |= {s for s, v in status.items() if v == "quote"}
                live_ok = {s for s, v in status.items() if v == "live"}
                ready = [x for x in syms if x not in missing and x not in done_early and x not in halted]
                if ready:
                    busy_on("收盘任务·提前算分")
                for s in ready:
                    try:
                        store.refresh(s)
                        done_early.add(s)
                    except Exception:      # noqa: BLE001  后面算分时会再试
                        log.exception("提前算分失败 %s", s)
                busy_off()
                if missing:
                    try:
                        qs = quotes.get(missing)
                    except Exception:      # noqa: BLE001
                        qs = {}
                    for s in list(missing):
                        q = qs.get(s)
                        qd = str((q or {}).get("time", ""))[:10]
                        if q and qd and ((q.get("halted") and qd == date) or qd < date):    # 当天停牌，或最新行情还是以前的
                            missing.remove(s); live_ok.discard(s); halted.append(s)
                wait_note = "、".join(store.name_of(s) for s in missing[:5])
                note = f"{len(syms) - len(missing) - len(halted)}/{len(syms) - len(halted)} 已有当天日K"
                if halted:
                    note += f"（停牌不等：{'、'.join(store.name_of(s) for s in halted[:5])}）"
                if missing:
                    note += f"，还在等：{wait_note}"
                R.step("等待数据", "running", note)
                n = market.now()
                if not missing or not wait or (n.hour, n.minute) >= deadline:
                    break
                time.sleep(interval)
            if missing:
                none = [s for s in missing if s not in live_ok]
                note = f"{len(missing)} 只缺当天正式日K"
                if live_ok:
                    note += f"，其中 {len(live_ok)} 只用收盘实时价代替"
                R.step("等待数据", "warn", note)
                if none:
                    if len(none) == len(syms):
                        R.step("算分与信号", "failed", "全部股票都没有当天数据")
                        _alert("等待数据", "到截止时间全部股票都没有当天日K", none)
                        R.finish("failed", "无当天数据")
                        return R.id
                    _alert("等待数据", f"到截止时间仍有 {len(none)} 只没有当天日K，其余照常算分", none)
                health.mark("daily", "missing" if none else "fallback", note)
            else:
                fq = [s for s in from_quote if s in syms]
                R.step("等待数据", "ok", f"{len(syms) - len(halted)}/{len(syms) - len(halted)}" +
                       (f"（{len(halted)} 只停牌：{'、'.join(store.name_of(s) for s in halted[:5])}）" if halted else "") +
                       (f"，{len(fq)} 只腾讯日K还没出、用收盘行情补：{'、'.join(store.name_of(s) for s in fq[:5])}" if fq else ""))
                health.mark("daily", "fallback" if fq else "ok",
                            f"{len(fq)} 只用收盘行情补当天日K" if fq else "")
        else:
            R.step("等待数据", "skipped", "手动重算")

        # 算分与信号（从这里到结束都在写库 / 推送，部署要等）
        busy_on("收盘任务·算分推送")
        failed = []
        for s in syms:
            try:
                store.refresh(s, include_live=(s in live_ok))
            except Exception as e:      # 单只失败不影响其他
                log.exception("算分失败 %s", s)
                failed.append(s)
        if failed:
            R.step("算分与信号", "warn", f"{len(syms) - len(failed)}/{len(syms)}，失败：" +
                   "、".join(store.name_of(s) for s in failed[:5]))
            _alert("算分与信号", f"{len(failed)} 只计算失败，其余照常", failed)
        else:
            R.step("算分与信号", "ok", f"{len(syms)} 只")

        # 推送
        _push_close(R, date, failed, manual)

        # 信号冻结记录（当天出的信号原样存下，之后规则改了也能对照“当时说了什么”）
        try:
            from . import perf
            n = perf.freeze(date)
            R.step("信号冻结", "ok", f"新存 {n} 条")
        except Exception as e:
            log.exception("信号冻结")
            R.step("信号冻结", "warn", type(e).__name__)
        # 排行榜（含随机对照）、指标上线后 vs 回测
        try:
            board.refresh_cache()
            from . import perf
            perf.refresh_cache()
            R.step("排行榜", "ok")
        except Exception as e:
            log.exception("排行榜")
            R.step("排行榜", "warn", type(e).__name__)
        # 自选日报（失败不影响信号）
        try:
            ok_n, ds = report.generate(syms)
            R.step("日报", "ok" if ok_n == len(syms) else "warn", f"{ok_n}/{len(syms)} 只")
        except Exception as e:
            log.exception("日报")
            R.step("日报", "warn", type(e).__name__)
        # 分钟线留存（腾讯只给最近 320 根，必须每天存；失败不影响信号）
        try:
            if config.S.data_source != "parquet" and syms:
                ok_n, rows_n = minutes.save(syms)
                try:        # 大盘指数分钟线（2026-12-21 起存，以后给日内做T加大盘过滤用）
                    minutes.save(list(minutes.INDEXES))
                except Exception as e:      # noqa: BLE001
                    log.warning("指数分钟线保存失败：%s", e)
                R.step("分钟线", "ok" if ok_n == len(syms) else "warn", f"{ok_n}/{len(syms)} 只，{rows_n} 行")
                health.mark("minutes", "ok" if ok_n == len(syms) else "missing", "" if ok_n == len(syms) else f"{len(syms) - ok_n} 只没存上")
        except Exception as e:
            log.warning("分钟线保存失败：%s", e)
            R.step("分钟线", "warn", type(e).__name__)
        # 做T提示试运行记账（2026-12-22 起；只用刚存的分钟线复盘，失败不影响别的）
        try:
            from . import intraday
            if syms and str(market.today()) >= intraday.LIVE["start"]:
                ns, nr = intraday.record_forward(str(market.today()), syms)
                R.step("做T试运行", "ok", f"复盘 {ns} 只，按 {intraday.live_for(str(market.today()))['key']} 做了 {nr} 轮")
        except Exception as e:
            log.warning("做T试运行记账失败：%s", e)
            R.step("做T试运行", "warn", type(e).__name__)
        # 大盘转弱 + 顶部模型的模拟跟踪（2026-12-24 起，只记账，不推送、页面不当信号）
        try:
            from . import tresearch12
            r12 = tresearch12.record(str(market.today()), syms) if syms else None
            if r12:
                R.step("大盘转弱先卖 模拟", "ok", f"{r12[0]} 只，做了 {r12[1]} 轮")
        except Exception as e:
            log.warning("大盘转弱先卖 模拟记账失败：%s", e)
            R.step("大盘转弱先卖 模拟", "warn", type(e).__name__)
        # “放量见顶”提醒的实际结果（2026-12-31 起，只记账）
        try:
            if syms and config.S.data_source != "parquet":
                from . import voltop
                vn, vm = voltop.record(str(market.today()), syms)
                R.step("放量见顶记录", "ok", f"{vn} 只，提醒 {vm} 次")
        except Exception as e:
            log.warning("放量见顶记录失败：%s", e)
            R.step("放量见顶记录", "warn", type(e).__name__)
        # 数据不全就提醒管理员（一天一次）
        try:
            bad = health.problems(["daily", "minutes"], at_least="est")
            if bad:
                health.alert_once("close", "收盘数据不全", [f"{n}：{lb}" + (f"（{nt}）" if nt else "") for n, lb, nt in bad])
        except Exception as e:
            log.warning("数据提醒失败：%s", e)
        try:
            free = shutil.disk_usage(config.S.db_path).free / 2**30
            if free < 2:
                health.alert_once("disk", "服务器磁盘快满了",
                                  [f"剩余 {free:.1f} GB（不到 2 GB）。磁盘满了以后数据库写不进去，收盘、量化、复盘都会失败",
                                   "去服务器看看哪些目录在变大（df -h / du -xsh /srv/* /home/*）"])
        except Exception as e:      # noqa: BLE001
            log.warning("数据提醒失败：%s", e)
        R.finish("ok" if not failed else "warn")
        # 兜底：15:35 的市场任务今天没跑（比如部署当天定时器还没装上、或任务被中断），收盘任务结束时补跑一次
        if not manual and (market.now().hour, market.now().minute) >= (15, 40):
            busy_off()
            run_market(date)
    except Exception as e:
        log.exception("收盘任务失败")
        R.finish("failed", f"{type(e).__name__}: {e}"[:200])
        _alert("收盘任务", f"{type(e).__name__}")
    finally:
        busy_off()
    return R.id


def run_market(date=None, force=False):
    """15:35 市场部分（不等自选股日K）：板块日K → 量化 · 热点主线 → 量化 · 双涨停 → 板块数据导出 → 竞价结果 → 证券列表。
    以前放在收盘任务里，一只自选股缺数据就要跟着等到 19:00。今天已经跑过（或正在跑）就不再跑，除非 force。"""
    done = db.q1("SELECT id FROM run WHERE task='market' AND date=? AND (status IN ('ok','warn') OR "
                 "(status='running' AND started > datetime('now','localtime','-2 hours'))) ORDER BY id DESC LIMIT 1",
                 (str(date or market.today()),))
    if done and not force:
        log.info("[market] 今天已经跑过（run %s），不重复跑", done["id"])
        return done["id"]
    R = Run("market", date)
    date = R.date
    try:
        if not market.is_trading_day(market.today()):
            R.step("交易日检查", "skipped", "非交易日")
            R.finish("skipped", "非交易日")
            return R.id
        R.step("交易日检查", "ok")
        busy_on("市场任务")
        # 板块热点：把跟踪的板块和沪深300 的日K补到最新（失败不影响信号）
        try:
            if config.S.data_source != "parquet":
                from . import sectors
                ok_n, tot = sectors.snapshot()
                try:
                    sectors.catalog()           # 顺手存一份全部概念的收盘涨跌（东方财富白天连不上时下拉列表按它排序）
                except Exception as e:      # noqa: BLE001
                    log.info("板块列表涨跌没取到：%s", e)
                if tot:
                    est = db.q1("SELECT COUNT(*) n FROM board_bar WHERE date=? AND est>0", (date,))["n"]
                    R.step("板块", "ok" if ok_n == tot else "warn", f"{ok_n}/{tot} 个" + (f"，{est} 个按成分股估算" if est else ""))
        except Exception as e:
            log.warning("板块日K更新失败：%s", e)
            R.step("板块", "warn", type(e).__name__)
        # 量化交易（热点主线做T版）：结算模拟账户、生成明日计划（失败不影响信号）
        try:
            if config.S.data_source != "parquet":
                from . import quant
                q = quant.settle(date)
                if q.get("skipped"):
                    R.step("量化交易", "skipped", q["skipped"])
                else:
                    R.step("量化交易", "ok", f"净值 {q['nav'] / 1e4:,.0f} 万，成交 {q['trades']} 笔，明日计划 {q['orders']} 条"
                           + (f"，新主线 {q['new_lines']} 条" if q.get("new_lines") else ""))
        except Exception as e:
            log.exception("量化交易")
            R.step("量化交易", "warn", f"{type(e).__name__}: {e}"[:120])
        # 量化交易 · 双涨停（第二个模拟账户，和热点主线并行）
        try:
            if config.S.data_source != "parquet":
                from . import dbl
                d = dbl.settle(date)
                if d.get("skipped"):
                    R.step("双涨停", "skipped", d["skipped"])
                else:
                    R.step("双涨停", "ok", f"净值 {d['nav'] / 1e4:,.0f} 万，持仓 {d['n_pos']} 只；今天涨停 {d['ups']} 只，新连板 {d['new']}，"
                           f"进入观察 {d['watch_new']}，买 {d['bought']} 笔、卖 {d['sold']} 笔")
        except Exception as e:
            log.exception("双涨停")
            R.step("双涨停", "warn", f"{type(e).__name__}: {e}"[:120])
        # 量化交易 · 底部放量（第三个模拟账户：选股自动、观察回踩转强、买入手动、止损止盈自动）
        try:
            if config.S.data_source != "parquet":
                from . import bvol
                b = bvol.settle(date)
                if b.get("skipped"):
                    R.step("底部放量", "skipped", b["skipped"])
                else:
                    R.step("底部放量", "ok", f"净值 {b['nav'] / 1e4:,.0f} 万，持仓 {b['n_pos']} 只；日K补买 {b['bought']}、补卖 {b['sold']}，"
                           f"过期挂单 {b['expired']}" + (f"；观察名单：{b['watch']}" if b.get("watch") else ""))
        except Exception as e:
            log.exception("底部放量")
            R.step("底部放量", "warn", f"{type(e).__name__}: {e}"[:120])
        # 因子分：全市场日K（同花顺数据包 + 腾讯补当天）→ 49 个因子打分 → 记三个量化账户的买入（只标注，不拦截）
        try:
            if config.S.data_source != "parquet":
                from . import factors, hithink
                if hithink.configured() or factors.fx_dir().joinpath("bars.parquet").exists():
                    f = factors.daily(date)
                    R.step("因子分", "warn" if f.get("stale") else "ok",
                           f"打分 {f['scored']} 只（{f['score_date']}），日K {f['days']} 天 {f['symbols']} 只"
                           + ("，当天用腾讯补" if f.get("tx_today") else "") + (f"，新记账户买入 {f['tagged']} 笔" if f.get("tagged") else ""))
                else:
                    R.step("因子分", "skipped", "没有配置同花顺 API Key")
        except Exception as e:
            log.exception("因子分")
            R.step("因子分", "warn", f"{type(e).__name__}: {e}"[:120])
        # 日K做T当天确认的开仓信号标强弱（用刚更新的全市场日K）
        try:
            if config.S.data_source != "parquet":
                sg = db.q("SELECT symbol, side, score FROM signal WHERE date=? AND indicator=? AND role='open'", (date, params.main_indicator()))
                if sg:
                    from . import cgrade
                    n = cgrade.record(date, "close", [(r["symbol"], r["side"], r["score"], (lambda b: b[b.date.astype(str) <= date])(store.load_bars(r["symbol"]))) for r in sg])
                    R.step("信号强弱", "ok", f"{n}/{len(sg)} 个开仓信号")
        except Exception as e:      # noqa: BLE001
            log.warning("信号强弱没标：%s", e)
            R.step("信号强弱", "warn", f"{type(e).__name__}: {e}"[:120])
        # 板块数据导出给板块点评任务（写进 Supabase；没配置就只存文件）
        try:
            if config.S.data_source != "parquet":
                n, sent = export_watch()
                R.step("板块数据导出", "ok" if sent or not feed.configured() else "warn",
                       f"{n} 个板块" + ("，已写进 Supabase" if sent else "，Supabase 没写进去" if feed.configured() else ""))
        except Exception as e:
            log.warning("板块数据导出失败：%s", e)
            R.step("板块数据导出", "warn", type(e).__name__)
        # 竞价抢筹：全市场收盘存下来（明天算竞价额占昨天成交额、看今天抢筹的结果）
        try:
            if config.S.data_source != "parquet":
                from . import auction
                n, bad_b = auction.eod(date)
                R.step("竞价结果", "ok" if n and not bad_b else "warn", f"全市场收盘 {n} 只" + (f"，{bad_b} 批取不到" if bad_b else ""))
        except Exception as e:
            log.warning("竞价结果失败：%s", e)
            R.step("竞价结果", "warn", type(e).__name__)
        # 数据不全就提醒管理员（一天一次）
        try:
            bad = health.problems(["board_bar", "hs300", "hfq"], at_least="est")
            if bad:
                lines = [f"{n}：{lb}" + (f"（{nt}）" if nt else "") for n, lb, nt in bad]
                if any(n.startswith("板块日K") for n, _, _ in bad):
                    lines.append("板块日K是估算的：量化“板块在 10 日线上才买”今天按估算判断；缺失的板块明天不挂买单")
                health.alert_once("market", "收盘数据不全（板块 / 量化）", lines)
        except Exception as e:
            log.warning("数据提醒失败：%s", e)
        # 证券列表（超过 7 天才刷新；失败不影响信号）
        try:
            if config.S.data_source != "parquet" and instruments.is_stale():
                R.step("证券列表", "ok", f"{instruments.refresh()} 条")
        except Exception as e:
            log.warning("证券列表刷新失败：%s", e)
            R.step("证券列表", "warn", type(e).__name__)
        # 量化三个账户今天新买的持仓股：补日K（个股详情页能看；明天起随收盘任务更新）
        try:
            if config.S.data_source != "parquet":
                qd = ensure_quant_data()
                if qd["added"] or qd["failed"]:
                    R.step("量化持仓日K", "warn" if qd["failed"] else "ok",
                           f"补了 {len(qd['added'])} 只" + (f"，{len(qd['failed'])} 只失败" if qd["failed"] else ""))
        except Exception as e:      # noqa: BLE001
            log.exception("量化持仓补日K失败")
            R.step("量化持仓日K", "warn", type(e).__name__)
        steps = db.q("SELECT status FROM run_step WHERE run_id=?", (R.id,))
        R.finish("warn" if any(x["status"] in ("warn", "failed") for x in steps) else "ok")
    except Exception as e:
        log.exception("市场任务失败")
        R.finish("failed", f"{type(e).__name__}: {e}"[:200])
        _alert("市场任务", f"{type(e).__name__}")
    finally:
        busy_off()
    return R.id


def _push_close(R, date, failed, manual):
    sw = params.push_switches()
    if not sw.get("close"):
        R.step("推送", "skipped", "推送开关已关")
        return
    payloads, mobiles, lines = push.build_close(date, failed)
    prev = push.already_sent(date, "close")
    if prev:
        old = json.loads(prev["summary"] or "[]")
        if push.digest_of(lines) == prev["digest"]:
            R.step("推送", "skipped", "今天已推送，清单没有变化")
            return
        payloads = push.correction(date, old, lines)
    if not payloads:
        R.step("推送", "skipped", "今日无信号")
        return
    if mobiles:
        payloads.append(push.mobile_mention(mobiles))
    try:
        n = push.send(payloads)
        push.record(date, "close", "ok", n, summary=lines, digest=push.digest_of(lines))
        R.step("推送", "ok", f"{len(payloads)} 条" + ("（更正）" if prev else ""))
    except push.PushError as e:
        push.record(date, "close", "failed", 3, summary=lines)
        R.step("推送", "failed", str(e))


def intraday_slot(now=None):
    """盘中预警是哪一场：上午 11:00（2026-12-23 用户加）还是下午 14:30。推送各记各的，互不挡。"""
    n = now or market.now()
    return ("11:00", "intraday_am") if n.hour < 12 else ("14:30", "intraday")


def run_intraday():
    R = Run("intraday")
    date = R.date
    slot, push_kind = intraday_slot()
    try:
        if not market.is_trading_day(market.today()):
            R.step("交易日检查", "skipped", "非交易日")
            R.finish("skipped", "非交易日")
            return R.id
        R.step("交易日检查", "ok")
        syms = store.universe()
        frac = market.elapsed_trading_fraction()
        P = params.current()
        ks = params.enabled_indicators()
        est, nolive, rows, est_sig, opens = {}, [], [], [], []
        for s in syms:
            try:
                bars, meta, live = store.fetch(s, include_live=False)
            except Exception:
                nolive.append(s)
                continue
            if live is None or str(live["date"]) != date:
                nolive.append(s)
                continue
            b = store.with_turnover(s, engine.with_estimated_today(bars, live, frac), refresh=False)
            st_row = db.q1("SELECT anchor_date FROM stocks WHERE symbol=?", (s,))
            try:        # 用和收盘一样的回放规则，看“按现在的价格收盘”会不会出信号
                res = engine.compute(b, st_row["anchor_date"] if st_row else None)
                g = res["g"]
                for k in ks:
                    for e in res["events"][k]:
                        if e.date == date:
                            est_sig.append((date, s, k, e.side, e.direction, e.role, e.reason or "",
                                            None if e.score is None else round(float(e.score), 2), round(float(e.close), 3)))
                            if k == params.main_indicator() and e.role == "open":
                                opens.append((s, e.side, e.score, b))
            except Exception:          # noqa: BLE001
                log.exception("%s 回放失败 %s", slot, s)
                g = ind.compute_all(b)
            i = len(g) - 1
            atr = float(g["atr"].iat[i]) if g["atr"].iat[i] == g["atr"].iat[i] else None
            close = float(g["close"].iat[i])
            for k in ind.INDICATORS:
                sc = g["score_" + k].iat[i]
                sc = None if sc != sc else float(sc)
                rows.append((s, date, k, "est", None if sc is None else round(sc, 2),
                             ind.label(sc, k) if sc is not None else "数据不足", "[]", ind.__version__))
                if k not in ks or sc is None:
                    continue
                tr = db.q1("SELECT * FROM track WHERE symbol=? AND indicator=?", (s, k))
                s_th, b_th = P["thresholds"][k]
                name = params.short(k)
                state = tr["state"] if tr else "idle"
                hint, kind = None, None
                if state not in ("short", "long"):             # 空闲：可能开正T（卖出）或反T（买入）
                    if sc >= s_th - 5:
                        hint, kind = f"估 <font color=\"warning\">{sc:+.0f}</font>　{name}可能卖出（正T开仓）", "sell"
                    elif sc <= b_th + 5:
                        hint, kind = f"估 <font color=\"info\">{sc:+.0f}</font>　{name}可能买入（反T开仓）", "buy"
                else:
                    tp, sl = tr["tp_price"], tr["sl_price"]
                    a = tr["atr"] or atr or 0
                    snap = json.loads(tr["params"] or "{}")
                    sth, bth = snap.get("sell", s_th), snap.get("bottom", b_th)
                    if state == "short":                        # 正T：等买回
                        kind = "buy"
                        if sc <= bth + 5:
                            hint = f"估 <font color=\"info\">{sc:+.0f}</font>　{name}可能买回（正T平仓）"
                        elif tp and close <= tp + 0.5 * a:
                            hint = f"现价 {close:.2f} / 回补价 {tp:.2f}　接近{name}买回（止盈）"
                        elif sl and close >= sl - 0.5 * a:
                            hint = f"现价 {close:.2f} / 止损价 {sl:.2f}　接近{name}买回（止损）"
                    else:                                       # 反T：等卖出
                        kind = "sell"
                        if sc >= sth - 5:
                            hint = f"估 <font color=\"warning\">{sc:+.0f}</font>　{name}可能卖出（反T平仓）"
                        elif tp and close >= tp - 0.5 * a:
                            hint = f"现价 {close:.2f} / 止盈价 {tp:.2f}　接近{name}卖出（止盈）"
                        elif sl and close <= sl + 0.5 * a:
                            hint = f"现价 {close:.2f} / 止损价 {sl:.2f}　接近{name}卖出（止损）"
                if hint:
                    est.setdefault(s, []).append({"indicator": k, "kind": kind, "score": sc, "text": hint})
        from . import orders
        if rows:
            with db.tx() as c:
                orders.save(c, date, slot, est_sig)
                c.execute("DELETE FROM score WHERE date=? AND basis='est'", (date,))
                c.executemany("INSERT OR REPLACE INTO score VALUES(?,?,?,?,?,?,?,?)", rows)
                c.execute("DELETE FROM est_signal WHERE date=?", (date,))
                c.executemany("INSERT OR REPLACE INTO est_signal(date,symbol,indicator,side,direction,role,reason,score,price,created_at) "
                              "VALUES(?,?,?,?,?,?,?,?,?,datetime('now','localtime'))", est_sig)
        halted = []
        if nolive:      # 没有当天实时K线的，看行情是不是停牌（停牌不算缺）
            try:
                qs = quotes.get(nolive)
            except Exception:       # noqa: BLE001
                qs = {}
            halted = [s for s in nolive if (qs.get(s) or {}).get("halted") and str((qs.get(s) or {}).get("time", ""))[:10] == date]
            nolive = [s for s in nolive if s not in halted]
        if syms and nolive and len(nolive) + len(halted) == len(syms):
            R.step("取实时行情", "failed", "没有拿到实时行情")
            R.finish("failed", "无实时行情")
            _alert(f"{slot} 盘中预警", "没有拿到实时行情（TSP 行情服务未运行或非交易时段）")
            return R.id
        R.step("取实时行情", "ok" if not nolive else "warn",
               f"{len(syms) - len(nolive) - len(halted)}/{len(syms) - len(halted)}" + (f"，缺 {len(nolive)} 只" if nolive else "") +
               (f"（{len(halted)} 只停牌：{'、'.join(store.name_of(s) for s in halted[:5])}）" if halted else ""))
        R.step("估算分", "ok", f"{sum(len(v) for v in est.values())} 条预警，按现价收盘会出 {len(est_sig)} 个信号")
        if not params.push_switches().get("intraday"):
            R.step("推送", "skipped", "推送开关已关")
        elif slot == "11:00":                            # 2026-12-24 用户：14:30 推送就够了；11:00 只在页面显示
            R.step("推送", "skipped", "11:00 只在页面显示，14:30 才推送")
        elif push.already_sent(date, push_kind):
            R.step("推送", "skipped", f"今天 {slot} 已推送")
        else:
            payloads, mobiles = push.build_intraday(date, est, slot, est_sig)
            if not payloads:
                R.step("推送", "skipped", "没有预警")
            else:
                if mobiles:
                    payloads.append(push.mobile_mention(mobiles))
                try:
                    push.send(payloads, retries=0)
                    push.record(date, push_kind, "ok")
                    R.step("推送", "ok", f"{len(payloads)} 条")
                except push.PushError as e:
                    push.record(date, push_kind, "failed")
                    R.step("推送", "failed", str(e))     # 盘中预警允许失败，只记录不重试
        if opens and config.S.data_source != "parquet":     # 开仓预信号标强弱（要取全市场行情，放在推送后面，不耽误推送）
            try:
                from . import cgrade
                R.step("信号强弱", "ok", f"{cgrade.record(date, slot, opens)}/{len(opens)} 个开仓预信号")
            except Exception as e:      # noqa: BLE001
                log.warning("信号强弱没标：%s", e)
                R.step("信号强弱", "warn", f"{type(e).__name__}: {e}"[:120])
        R.finish("ok")
    except Exception as e:
        log.exception("盘中预警失败")
        R.finish("failed", f"{type(e).__name__}: {e}"[:200])
    return R.id


def export_watch():
    """导出跟踪的板块数据（sectors/watch.json），并写进 Supabase 给板块点评任务读。返回 (板块数, 是否写进 Supabase)。"""
    from . import sectors
    path, n = sectors.export()
    sent = feed.push_watch(json.loads(path.read_text(encoding="utf-8"))) if feed.configured() else False
    return n, sent


def run_feed_pull():
    """取回定时任务写在 Supabase 的复盘和板块点评（每 5 分钟，18:00–22:00）。当天的复盘第一次取到时推企业微信群。
    不记任务运行记录（太频繁），结果写在设置 feed_last 里。返回 0 / 1。"""
    today = str(market.today())
    if not feed.configured():
        return 0
    from . import reviews
    try:
        got = feed.pull()
        try:
            got["mainline"] = feed.pull_mainlines()
        except feed.FeedError as e:              # 主线取不到不影响复盘
            log.warning("Claude 主线没取回：%s", e)
        health.mark("feed", "ok")
        db.put_setting("feed_last", json.dumps({"at": f"{market.now():%Y-%m-%d %H:%M}", "ok": True, "got": got}, ensure_ascii=False))
        if market.is_trading_day(market.today()) and market.now().strftime("%H:%M") >= "19:30" and not reviews._path(today).is_file():
            health.alert_once("review", "今天的大盘复盘还没同步过来", ["定时任务 18:30 开始写，正常 18:45 前会写进 Supabase",
                                                                        "可能任务失败了，看看邮箱里有没有失败说明"])
        try:
            from . import bvol
            got["picks"] = bvol.pull()["new"]          # 底部放量选股：盘中没取到时这里补
        except Exception as e:                       # noqa: BLE001  选股取不到不影响复盘
            log.warning("底部放量选股没取回：%s", e)
        if got["review"] or got["sector"]:
            log.info("取回文章：复盘 %s，板块点评 %s", got["review"], got["sector"])
        if today in got["review"]:
            run_review_push(today)
        return 0
    except feed.FeedError as e:
        health.mark("feed", "missing", str(e)[:100])
        db.put_setting("feed_last", json.dumps({"at": f"{market.now():%Y-%m-%d %H:%M}", "ok": False, "error": str(e)}, ensure_ascii=False))
        log.warning("取回文章失败：%s", e)
        return 1


def run_sector_export():
    """导出跟踪的板块数据给 Claude 写点评（写进 Supabase；收盘任务也会做一次）。"""
    R = Run("sector_export", str(market.today()))
    try:
        if not market.is_trading_day(market.today()):
            R.finish("skipped", "非交易日")
            return R.id
        n, sent = export_watch()
        R.step("导出", "ok", f"{n} 个板块" + ("，已写进 Supabase" if sent else ""))
        R.finish("ok")
    except Exception as e:
        log.exception("板块导出失败")
        R.finish("failed", f"{type(e).__name__}: {e}"[:200])
    return R.id


def run_review_push(date=None):
    """大盘复盘推送：复盘同步到服务器后由 GitHub 工作流调用。同一天只推一次。"""
    from . import reviews
    date = str(date or market.today())
    R = Run("review_push", date)
    try:
        if not reviews._path(date).is_file():
            R.step("找文章", "skipped", f"没有 {date} 的复盘")
            R.finish("skipped", "没有文章")
            return R.id
        R.step("找文章", "ok", "全文发群")
        if not params.push_switches().get("review"):
            R.step("推送", "skipped", "推送开关已关"); R.finish("ok"); return R.id
        if push.already_sent(date, "review"):
            R.step("推送", "skipped", "今天已推送"); R.finish("ok"); return R.id
        payloads = push.build_review(date)
        if not payloads:
            R.step("推送", "skipped", "群机器人未配置"); R.finish("ok"); return R.id
        try:
            n = push.send(payloads, retries=2, wait=10)
            push.record(date, "review", "ok", n)
            R.step("推送", "ok", f"{len(payloads)} 条（{'文字 + 长图' if len(payloads) > 1 else '文字'}）")
        except push.PushError as e:
            push.record(date, "review", "failed", 2)
            R.step("推送", "failed", str(e))
        R.finish("ok")
    except Exception as e:
        log.exception("大盘复盘推送失败")
        R.finish("failed", f"{type(e).__name__}: {e}"[:200])
    return R.id


def ensure_data(symbol):
    """补齐日K、回放信号、跑历史评估（加自选、加持仓共用）。已被别人关注的股票直接用现有结果。"""
    st = store.ensure_stock(symbol)
    exists = db.q1("SELECT 1 FROM signal WHERE symbol=? LIMIT 1", (symbol,)) or db.q1(
        "SELECT 1 FROM bars WHERE symbol=? LIMIT 1", (symbol,))
    if not exists:
        store.refresh(symbol)
    if not db.q1("SELECT 1 FROM evaluation WHERE symbol=? LIMIT 1", (symbol,)):
        try:
            evaluate.evaluate(symbol)
        except Exception:
            log.exception("评估失败 %s", symbol)
    return st


def ensure_quant_data():
    """量化模拟账户的持仓股：没补过日K的补上（补齐日K、回放信号、历史评估，同加自选），之后每天收盘随 universe 一起更新。"""
    done, bad = [], []
    for s in store.quant_symbols():
        if db.q1("SELECT 1 FROM stocks WHERE symbol=?", (s,)) and db.q1("SELECT 1 FROM bars WHERE symbol=? LIMIT 1", (s,)):
            continue
        try:
            ensure_data(s)
            done.append(s)
        except Exception as e:      # noqa: BLE001
            log.warning("量化持仓补日K失败 %s：%s", s, e)
            bad.append(s)
    return {"added": done, "failed": bad}


def add_stock(user_id, symbol, group=""):
    """加自选。"""
    st = ensure_data(symbol)
    db.ex("INSERT OR IGNORE INTO watchlist(user_id,symbol,group_name) VALUES(?,?,?)", (user_id, symbol, group))
    return st


def backup(keep_days=10):
    d = Path(config.S.backup_dir)
    d.mkdir(parents=True, exist_ok=True)
    dst = d / f"tsignal-{market.today():%Y%m%d}.db"
    src = sqlite3.connect(config.S.db_path)
    out = sqlite3.connect(dst)
    with out:
        src.backup(out)
    src.close()
    out.close()
    import gzip
    for f in sorted(d.glob("tsignal-*.db"))[:-1]:                 # 只留最新一份原样，旧的压缩
        with open(f, "rb") as a, gzip.open(f.with_suffix(".db.gz"), "wb") as b:
            shutil.copyfileobj(a, b)
        f.unlink()
    for f in sorted(d.glob("tsignal-*.db.gz"))[:-(keep_days - 1)]:
        f.unlink()
    return str(dst)
