"""多年 5 分钟K（2026-12-23 用户同意）：日内模型只有一年数据、只见过一两种行情，后半年就失效（docs/strategy.md 4.41、4.42）；
日线量价 v2 是把训练期拉长到 7 年才稳住的。这里给研究用的同一批股票（data/b5 里那 125 只）下多年 5 分钟K，存 data/b5h/。

- probe()：先看 BaoStock 的 5 分钟K最早能取到哪年（每年 1 月、7 月各取一周），顺便报磁盘剩余。
- 下载在低优先级子进程里跑（nice 19），不占网页进程；网站服务 KillMode=process，部署重启不会停掉它（2026-12-23 起）；按年分段取、每只存一个 parquet；
  已经下好且覆盖到起始日期的跳过（断了可以接着下）。
注意：股票是“现在的”中证 500 成分股抽样 + 自选 / 持仓，早几年的样本有幸存者偏差；日内做T只比相对好坏，影响不大，但要记着。

  python -m app.b5hist 2019-01-01      # 子进程入口
"""
import datetime as dt
import json
import os
import shutil
import sys
import time

from . import bsdata, market

NAME = "b5h"


def _sp():
    return bsdata.folder(NAME) / "_state.json"


def _state(**kw):
    p = _sp()
    st = {}
    if p.exists():
        try:
            st = json.loads(p.read_text())
        except Exception:      # noqa: BLE001
            st = {}
    st.update(kw)
    p.write_text(json.dumps(st, ensure_ascii=False))
    return st


def probe(bs=None):
    if bs is None:
        import baostock as bs      # noqa: PLC0415
    out = {"years": {}, "disk_free_gb": round(shutil.disk_usage(bsdata.folder(NAME)).free / 2 ** 30, 1)}
    lg = bs.login()
    if lg.error_code != "0":
        return {"ok": False, "msg": f"BaoStock 登录失败：{lg.error_msg}"}
    try:
        for y in range(2014, market.today().year + 1):
            for mo in (1, 7):
                a = dt.date(y, mo, 5)
                if a > market.today():
                    continue
                n = {}
                for s in ("600519.SH", "000001.SZ"):
                    try:
                        n[s] = len(bsdata.fetch(bs, s, str(a), str(a + dt.timedelta(days=7))))
                    except Exception as e:      # noqa: BLE001
                        n[s] = f"{type(e).__name__}"
                out["years"][f"{y}-{mo:02d}"] = n
    finally:
        try:
            bs.logout()
        except Exception:      # noqa: BLE001
            pass
    have = [k for k, v in out["years"].items() if all(isinstance(x, int) and x > 0 for x in v.values())]
    out["earliest"] = have[0] if have else None
    out["ok"] = True
    out["symbols"] = len(bsdata.symbols())
    return out


def covered(symbol, start):
    rows = bsdata.load(symbol, NAME)
    return bool(rows) and rows[0]["dt"][:10] <= (dt.date.fromisoformat(start) + dt.timedelta(days=15)).isoformat()


def _relogin(bs):
    try:
        bs.logout()
    except Exception:      # noqa: BLE001
        pass
    try:
        bs.login()
    except Exception:      # noqa: BLE001
        pass


def download(start, bs=None, sleep=time.sleep):
    if bs is None:
        import baostock as bs      # noqa: PLC0415
    syms = bsdata.symbols()
    _state(running=True, pid=os.getpid(), start=start, total=len(syms), done=0, rows=0, errors=[], skipped=0,
           started=market.now().isoformat(timespec="seconds"), finished=None, msg="登录")
    lg = bs.login()
    if lg.error_code != "0":
        _state(running=False, msg=f"BaoStock 登录失败：{lg.error_msg}", finished=market.now().isoformat(timespec="seconds"))
        return
    done = rows = skipped = 0
    errors = []
    end = market.today()
    try:
        for s in syms:
            if covered(s, start):
                skipped += 1; done += 1
                _state(done=done, skipped=skipped)
                continue
            got = []
            y0 = dt.date.fromisoformat(start)
            try:
                while y0 <= end:
                    y1 = min(end, dt.date(y0.year, 12, 31))
                    for k in range(4):
                        try:
                            got += bsdata.fetch(bs, s, str(y0), str(y1))
                            break
                        except Exception:      # noqa: BLE001
                            if k == 3:
                                raise
                            # 2026-12-23 第一次下载跑到一半连接断了（10002007 网络接收错误），后面全失败：重新登录再试
                            sleep(5 * (k + 1))
                            _relogin(bs)
                    y0 = y1 + dt.timedelta(days=1)
                    sleep(0.1)
                rows += bsdata.save(s, got, NAME)
            except Exception as e:      # noqa: BLE001
                errors.append(f"{s}：{type(e).__name__} {e}"[:120])
                sleep(30)                  # 连着失败多半是对方限流 / 断线：歇一会儿、重新登录
                _relogin(bs)
            done += 1
            _state(done=done, rows=rows, errors=errors[-20:], msg=f"下载中 {done}/{len(syms)}")
        _state(msg=f"完成：{done - len(errors) - skipped} 只新下载，{skipped} 只已有，{len(errors)} 只失败，{rows} 根 5 分钟K（{start} ~ {end}）")
    finally:
        try:
            bs.logout()
        except Exception:      # noqa: BLE001
            pass
        _state(running=False, finished=market.now().isoformat(timespec="seconds"))


def start(start_date):
    import subprocess
    st = status()
    if st.get("running") and st.get("pid"):
        try:
            os.kill(st["pid"], 0)
            return {"ok": False, "msg": "已经在下载了"}
        except OSError:
            pass
    dt.date.fromisoformat(start_date)
    _state(running=True, msg="启动", pid=None)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = subprocess.Popen(["nice", "-n", "19", sys.executable, "-m", "app.b5hist", start_date], cwd=root,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    _state(pid=p.pid)
    return {"ok": True, "msg": f"开始下载（低优先级后台进程 {p.pid}）"}


def status():
    p = _sp()
    st = json.loads(p.read_text()) if p.exists() else {}
    st["files"] = len(bsdata.symbols(NAME))
    return st


if __name__ == "__main__":
    download(sys.argv[1] if len(sys.argv) > 1 else "2019-01-01")
