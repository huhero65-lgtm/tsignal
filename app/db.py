"""SQLite 存储。表结构见 docs/functional-design.md“数据模型与接口”。"""
import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  pw_hash TEXT NOT NULL,
  display_name TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'user',          -- admin | user
  wecom_at TEXT NOT NULL DEFAULT '',          -- 企业微信成员 ID 或手机号
  mention_on INTEGER NOT NULL DEFAULT 1,
  crm_user_id TEXT NOT NULL DEFAULT '',
  enabled INTEGER NOT NULL DEFAULT 1,
  must_change_pw INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  last_login TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL,
  expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS login_failures (
  username TEXT NOT NULL,
  ts TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS instrument (       -- 证券列表（联想搜索用）
  symbol TEXT PRIMARY KEY,
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  abbr TEXT NOT NULL DEFAULT '',              -- 拼音首字母
  kind TEXT NOT NULL DEFAULT 'stock',         -- stock | etf
  updated_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_instrument_code ON instrument(code);
CREATE TABLE IF NOT EXISTS stocks (
  symbol TEXT PRIMARY KEY,                    -- 600519.SH
  name TEXT NOT NULL DEFAULT '',
  anchor_date TEXT,                           -- 信号回放起点（首次进入系统时往前 250 个交易日，之后固定）
  list_date TEXT,
  first_bar TEXT,
  float_shares REAL,                          -- 流通股本（股，腾讯行情当前值；算换手率 / 筹码用）
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS t_alert (           -- 持仓做T提示的盘中提醒（2026-12-22 起；同一条只推一次）
  date TEXT NOT NULL, symbol TEXT NOT NULL, t TEXT NOT NULL, kind TEXT NOT NULL, side TEXT, price REAL, reason TEXT,
  created_at TEXT, pushed_at TEXT, PRIMARY KEY (date, symbol, t, kind)
);
CREATE TABLE IF NOT EXISTS t_forward (         -- 做T提示试运行记账（2026-12-22 起每天收盘后按当时的规则复盘一遍，只算没见过的日子）
  date TEXT NOT NULL, symbol TEXT NOT NULL, model TEXT NOT NULL, rounds INTEGER, pnl_t REAL, wins INTEGER,
  kinds TEXT, hints TEXT, PRIMARY KEY (date, symbol, model)
);
CREATE TABLE IF NOT EXISTS holding (          -- 我的持仓（2026-12-21 起，手动维护，和自选分开；做T分析用）
  user_id INTEGER NOT NULL, symbol TEXT NOT NULL,
  shares REAL NOT NULL DEFAULT 0, cost REAL, note TEXT NOT NULL DEFAULT '',
  added_at TEXT NOT NULL DEFAULT (datetime('now','localtime')), updated_at TEXT,
  PRIMARY KEY (user_id, symbol)
);
CREATE TABLE IF NOT EXISTS watch_group (      -- 自选分组（2026-12-23 起；股票的分组仍记在 watchlist.group_name，这里存分组本身和顺序，空分组也能有）
  user_id INTEGER NOT NULL, name TEXT NOT NULL, sort INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  PRIMARY KEY (user_id, name)
);
CREATE TABLE IF NOT EXISTS watchlist (
  user_id INTEGER NOT NULL,
  symbol TEXT NOT NULL,
  group_name TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  added_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  PRIMARY KEY (user_id, symbol)
);
CREATE TABLE IF NOT EXISTS bars (
  symbol TEXT NOT NULL, date TEXT NOT NULL,
  open REAL, high REAL, low REAL, close REAL, amount REAL,
  PRIMARY KEY (symbol, date)
);
CREATE TABLE IF NOT EXISTS report (            -- 自选日报（app/report.py），每只股票每天一份 JSON
  date TEXT NOT NULL, symbol TEXT NOT NULL, data TEXT NOT NULL, version TEXT, created_at TEXT,
  PRIMARY KEY (date, symbol)
);
CREATE TABLE IF NOT EXISTS board (             -- 东方财富行业 / 概念板块列表（板块热点用）
  code TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, abbr TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS board_bar (         -- 板块日K（IDX000300 = 沪深300，做强弱对照）
  code TEXT NOT NULL, date TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL,
  PRIMARY KEY (code, date)
);
CREATE TABLE IF NOT EXISTS src_health (       -- 数据源健康：每天每类数据的状态（ok / fallback 备用 / est 估算 / missing 缺失）
  date TEXT NOT NULL, item TEXT NOT NULL, status TEXT NOT NULL, worst TEXT NOT NULL, note TEXT,
  n INTEGER NOT NULL DEFAULT 0, last_ok TEXT, ts TEXT NOT NULL,
  PRIMARY KEY (date, item)
);
CREATE TABLE IF NOT EXISTS price_alert (      -- 盘中到价提醒：每只票每个价位一天只提醒一次
  date TEXT NOT NULL, symbol TEXT NOT NULL, kind TEXT NOT NULL, price REAL, ts TEXT NOT NULL,
  PRIMARY KEY (date, symbol, kind)
);
CREATE TABLE IF NOT EXISTS market_pool (       -- 每天的涨停 / 跌停 / 炸板 / 昨日涨停明细（app/pools.py，板块情绪周期用）
  date TEXT PRIMARY KEY, data TEXT NOT NULL, final INTEGER NOT NULL DEFAULT 0, src TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS claude_mainline (    -- Claude 每天盘后复盘时认定的市场主线（从 Supabase study_market 取回，2026-12-12 起）
  date TEXT PRIMARY KEY, data TEXT NOT NULL, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS sector_watch (      -- 每个用户自己跟踪的热点板块，tier 是用户手动定的分类（1 最热）
  user_id INTEGER NOT NULL, code TEXT NOT NULL, added_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  tier INTEGER NOT NULL DEFAULT 2,
  leader TEXT, leader_at TEXT,                  -- 用户手动指定的龙头（6 位代码）和指定的日期；空 = 系统自动认定
  PRIMARY KEY (user_id, code)
);
CREATE TABLE IF NOT EXISTS q_account (         -- 量化交易（热点主线做T版，app/quant.py）：模拟账户
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, name TEXT NOT NULL, start_date TEXT NOT NULL,
  init_cash REAL NOT NULL, cash REAL NOT NULL, params TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS q_line (            -- 主线：每次加入板块（或点“重新开始”）一条；cands 是开始那天定下的候选股
  id INTEGER PRIMARY KEY AUTOINCREMENT, account_id INTEGER NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL,
  tier INTEGER NOT NULL DEFAULT 2, start_date TEXT, end_date TEXT, cands TEXT NOT NULL DEFAULT '[]', info TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS q_pos (             -- 当前持仓（真实股数、含费用的总成本）
  account_id INTEGER NOT NULL, symbol TEXT NOT NULL, line_id INTEGER, shares INTEGER NOT NULL, cost_total REAL NOT NULL,
  buy_date TEXT NOT NULL, buy_px REAL NOT NULL, age INTEGER NOT NULL DEFAULT 0, cut INTEGER NOT NULL DEFAULT 0,
  last_px REAL, last_adj REAL, armed INTEGER NOT NULL DEFAULT 0,   -- armed：买入后收盘站上过 5 日线（之后跌破才算“破 5”）
  PRIMARY KEY (account_id, symbol)
);
CREATE TABLE IF NOT EXISTS q_order (           -- 计划 / 挂单：收盘后生成，exec_date 执行
  id INTEGER PRIMARY KEY AUTOINCREMENT, account_id INTEGER NOT NULL, plan_date TEXT NOT NULL, exec_date TEXT NOT NULL,
  symbol TEXT NOT NULL, line_id INTEGER, side TEXT NOT NULL, kind TEXT NOT NULL,   -- buy: limit；sell: all | half
  price_type TEXT NOT NULL, lim_adj REAL, lim_raw REAL, qty INTEGER, budget REAL, reason TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open', note TEXT NOT NULL DEFAULT '', updated_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_q_order ON q_order(account_id, exec_date, status);
CREATE TABLE IF NOT EXISTS q_trade (           -- 成交记录
  id INTEGER PRIMARY KEY AUTOINCREMENT, account_id INTEGER NOT NULL, date TEXT NOT NULL, time TEXT NOT NULL DEFAULT '',
  symbol TEXT NOT NULL, line_id INTEGER, side TEXT NOT NULL, shares INTEGER NOT NULL, price REAL NOT NULL, amount REAL NOT NULL,
  fee REAL NOT NULL, pnl REAL NOT NULL DEFAULT 0, reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS q_nav (             -- 每日净值
  account_id INTEGER NOT NULL, date TEXT NOT NULL, nav REAL NOT NULL, cash REAL NOT NULL, mv REAL NOT NULL,
  n_pos INTEGER NOT NULL, fees REAL NOT NULL DEFAULT 0, hs300 REAL, sh REAL, note TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (account_id, date)
);
CREATE TABLE IF NOT EXISTS q_bar (             -- 量化交易用日K：不复权价、成交量（股）、成交额，hfq = 后复权收盘
  symbol TEXT NOT NULL, date TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL, hfq REAL,
  PRIMARY KEY (symbol, date)
);
CREATE TABLE IF NOT EXISTS minute_bar (        -- 分钟线留存（不复权，成交量单位：股），供研究分时买卖点
  symbol TEXT NOT NULL, freq TEXT NOT NULL, dt TEXT NOT NULL,
  open REAL, high REAL, low REAL, close REAL, vol REAL,
  PRIMARY KEY (symbol, freq, dt)
);
CREATE TABLE IF NOT EXISTS score (
  symbol TEXT NOT NULL, date TEXT NOT NULL, indicator TEXT NOT NULL, basis TEXT NOT NULL,  -- close | est
  score REAL, label TEXT, triggers TEXT, version TEXT,
  PRIMARY KEY (symbol, date, indicator, basis)
);
CREATE TABLE IF NOT EXISTS est_signal (        -- 14:30 估算：按当时价格收盘会出的信号（同一套回放规则），15:30 收盘确认为准
  date TEXT NOT NULL, symbol TEXT NOT NULL, indicator TEXT NOT NULL, side TEXT NOT NULL,
  direction TEXT, role TEXT, reason TEXT, score REAL, price REAL, created_at TEXT,
  PRIMARY KEY (date, symbol, indicator, side)
);
CREATE TABLE IF NOT EXISTS relay_dev (         -- 学习站聊天：用户配对的电脑（app/relay.py），只存密钥哈希
  user_id INTEGER PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE, host TEXT, created_at TEXT, last_seen TEXT
);
CREATE TABLE IF NOT EXISTS relay_msg (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, chat TEXT NOT NULL, role TEXT NOT NULL, text TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL, error TEXT, title TEXT, prompt TEXT, session TEXT, created_at TEXT, updated_at TEXT
);
CREATE INDEX IF NOT EXISTS relay_msg_chat ON relay_msg(user_id, chat, id);
CREATE TABLE IF NOT EXISTS est_log (           -- 11:00 / 14:30 两场预信号都留着（2026-12-24 起，app/orders.py）；est_signal 只留最后一场
  date TEXT NOT NULL, slot TEXT NOT NULL, symbol TEXT NOT NULL, indicator TEXT NOT NULL, side TEXT NOT NULL,
  direction TEXT, role TEXT, reason TEXT, score REAL, price REAL, created_at TEXT, PRIMARY KEY (date, slot, symbol, indicator, side)
);
CREATE TABLE IF NOT EXISTS chan_grade (        -- 日K做T开仓信号的强弱（app/cgrade.py，2026-12-25 起试运行）：11:00 / 14:30 / close
  date TEXT NOT NULL, slot TEXT NOT NULL, symbol TEXT NOT NULL, side TEXT NOT NULL,
  grade TEXT NOT NULL, pred REAL, feats TEXT, PRIMARY KEY (date, slot, symbol, side)
);
CREATE TABLE IF NOT EXISTS signal (
  symbol TEXT NOT NULL, date TEXT NOT NULL, indicator TEXT NOT NULL, side TEXT NOT NULL,   -- sell | buy
  pair_no INTEGER NOT NULL, reason TEXT NOT NULL DEFAULT '', score REAL, close REAL,
  next_open REAL, base REAL, atr REAL, tp_price REAL, sl_price REAL, triggers TEXT,
  ret5 REAL, ret10 REAL, ret20 REAL, version TEXT,
  direction TEXT NOT NULL DEFAULT 'short',     -- short 正T（先卖后买）| long 反T（先买后卖）
  role TEXT NOT NULL DEFAULT 'open',           -- open 开仓 | close 平仓
  PRIMARY KEY (symbol, indicator, date, side)
);
CREATE INDEX IF NOT EXISTS signal_date ON signal(date);
-- 竞价抢筹记录（2026-12-17 起，app/auction.py）：auc_tick 全市场 9:15–9:26 每分钟快照（留 60 天），auc_raw 自选股原始字段（留 30 天），
-- auc_meta 当天昨收 / 涨停价 / 流通股，auc_day 每只股票的竞价指标，auc_eod 全市场收盘（算竞价额比和事后结果）
CREATE TABLE IF NOT EXISTS auc_tick (
  date TEXT NOT NULL, ts TEXT NOT NULL, symbol TEXT NOT NULL,
  px REAL, open REAL, vol REAL, amt REAL, b1p REAL, b1v REAL, a1p REAL, a1v REAL, b2v REAL, a2v REAL,
  PRIMARY KEY (date, ts, symbol)
);
CREATE TABLE IF NOT EXISTS auc_raw (date TEXT NOT NULL, ts TEXT NOT NULL, symbol TEXT NOT NULL, raw TEXT, PRIMARY KEY (date, ts, symbol));
CREATE TABLE IF NOT EXISTS auc_day (
  date TEXT NOT NULL, symbol TEXT NOT NULL, name TEXT, prev REAL, open REAL, vol REAL, amt REAL, up_limit REAL, float_sh REAL,
  b1p REAL, b1v REAL, a1p REAL, a1v REAL, px920 REAL, vol920 REAL, vol924 REAL, px_up INTEGER, px_steps INTEGER,
  prev_amt REAL, avg5_amt REAL,
  px_pre_max REAL, px924 REAL, imb920 REAL, imb924 REAL, imb_max REAL, imb_up INTEGER, imb_steps INTEGER,
  PRIMARY KEY (date, symbol)
);
CREATE TABLE IF NOT EXISTS auc_meta (date TEXT NOT NULL, symbol TEXT NOT NULL, prev REAL, up REAL, float_sh REAL, PRIMARY KEY (date, symbol));
CREATE TABLE IF NOT EXISTS auc_eod (date TEXT NOT NULL, symbol TEXT NOT NULL, open REAL, close REAL, high REAL, low REAL, amt REAL,
  PRIMARY KEY (date, symbol));
CREATE TABLE IF NOT EXISTS auc_opp (           -- 同花顺“集合竞价个股机会筛选”异动标签（竞价抢筹 / 竞价砸盘 / 涨停试盘 …，2026-12-21 起每天 9:26 存）
  date TEXT NOT NULL, symbol TEXT NOT NULL, warn_type TEXT NOT NULL, warn_name TEXT, name TEXT, ts TEXT,
  bid_price REAL, bid_change_ratio REAL, bid_amount REAL, previous_amount REAL, bid_volume REAL, previous_volume REAL,
  explain TEXT, grade TEXT, PRIMARY KEY (date, symbol, warn_type));
CREATE INDEX IF NOT EXISTS ix_auc_opp_name ON auc_opp(warn_name, date);
CREATE TABLE IF NOT EXISTS auc_ths_live (      -- 自选股 9:15–9:25 每分钟同时取一份同花顺实时竞价，核对腾讯竞价期间数据是否及时
  date TEXT NOT NULL, ts TEXT NOT NULL, symbol TEXT NOT NULL, price REAL, vol REAL, amt REAL, unmatched REAL,
  PRIMARY KEY (date, ts, symbol));
CREATE TABLE IF NOT EXISTS auc_ths (           -- 同花顺官方竞价终态（2026-12-20 起，9:26 后取一次；核对腾讯字段用）
  date TEXT NOT NULL, symbol TEXT NOT NULL, price REAL, pct REAL, vol REAL, amt REAL, unmatched REAL, turnover_pct REAL,
  yday_ratio_pct REAL, vol_ratio REAL, prev REAL, float_mcap REAL, PRIMARY KEY (date, symbol));
CREATE TABLE IF NOT EXISTS vp_flag (           -- 量价形态（indicators.vp_patterns，2026-12-17）：每只股票最近 250 天出现过的形态，收盘算分时重写
  symbol TEXT NOT NULL, date TEXT NOT NULL, key TEXT NOT NULL, PRIMARY KEY (symbol, date, key)
);
CREATE TABLE IF NOT EXISTS sig_live (          -- 信号冻结记录（2026-12-16 起，app/perf.py）：每天收盘把当时出的信号原样存下，之后规则改了也不变；src live = 当天收盘时出的，replay = 首次冻结时补的历史
  symbol TEXT NOT NULL, indicator TEXT NOT NULL, date TEXT NOT NULL, side TEXT NOT NULL, role TEXT NOT NULL, direction TEXT NOT NULL,
  pair_no INTEGER, close REAL, score REAL, version TEXT, src TEXT NOT NULL, frozen_at TEXT NOT NULL,
  PRIMARY KEY (symbol, indicator, date, side)
);
CREATE TABLE IF NOT EXISTS track (
  symbol TEXT NOT NULL, indicator TEXT NOT NULL,
  state TEXT NOT NULL,                        -- idle | short（正T 等买回）| long（反T 等卖出）
  sell_date TEXT,                             -- 开仓信号日期（历史列名，正T 是卖出日、反T 是买入日）
  direction TEXT,
  base REAL, atr REAL, tp_price REAL, sl_price REAL, days_used INTEGER,
  max_days INTEGER, params TEXT, updated_at TEXT,
  PRIMARY KEY (symbol, indicator)
);
CREATE TABLE IF NOT EXISTS evaluation (
  symbol TEXT NOT NULL, indicator TEXT NOT NULL,
  start TEXT, end TEXT, years REAL, ann_excess REAL, rounds_py REAL, winrate REAL,
  computed_at TEXT,
  PRIMARY KEY (symbol, indicator)
);
CREATE TABLE IF NOT EXISTS run (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL, task TEXT NOT NULL, status TEXT NOT NULL,
  started TEXT, finished TEXT, note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS run_step (
  run_id INTEGER NOT NULL, step TEXT NOT NULL, status TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '', ts TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  PRIMARY KEY (run_id, step)
);
CREATE TABLE IF NOT EXISTS push_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL,
  retries INTEGER NOT NULL DEFAULT 0, users TEXT NOT NULL DEFAULT '',
  summary TEXT NOT NULL DEFAULT '', digest TEXT NOT NULL DEFAULT '',
  ts TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS setting (
  key TEXT PRIMARY KEY, value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cache (
  key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS rl_item (            -- TRS 股票限制名单（合规邮件导入，app/restricted.py）；ukey = 交易所:代码，未上市用中文名
  deal TEXT NOT NULL, ukey TEXT NOT NULL, mk TEXT, code TEXT, name TEXT NOT NULL, name_en TEXT,
  level TEXT NOT NULL, ipo INTEGER NOT NULL DEFAULT 0, complete INTEGER NOT NULL DEFAULT 1,
  rules TEXT NOT NULL DEFAULT '{}', added TEXT NOT NULL, updated TEXT NOT NULL,
  PRIMARY KEY (deal, ukey)
);
CREATE TABLE IF NOT EXISTS rl_log (             -- 限制名单每次导入：方式、增删明细、邮件里的出单 / 入单提示
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  by_user TEXT, mode TEXT, n INTEGER, added TEXT, removed TEXT, notes TEXT, warnings TEXT, as_of TEXT
);
"""

_local = threading.local()
_init_lock = threading.Lock()
_inited = set()


def _connect(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=30, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=30000")
    return con


MIGRATIONS = [("signal", "direction", "TEXT NOT NULL DEFAULT 'short'"), ("signal", "role", "TEXT NOT NULL DEFAULT 'open'"),
              ("track", "direction", "TEXT"), ("stocks", "float_shares", "REAL"),
              ("sector_watch", "tier", "INTEGER NOT NULL DEFAULT 2"),
              ("sector_watch", "leader", "TEXT"), ("sector_watch", "leader_at", "TEXT"), ("q_pos", "armed", "INTEGER NOT NULL DEFAULT 0"),
              ("board_bar", "est", "INTEGER NOT NULL DEFAULT 0"),
              # 竞价抢筹 v1（2026-12-17）：9:20 前最高撮合价、9:24 撮合价、未匹配量（股，正 = 买单多、负 = 卖单多）及其走势
              ("auc_day", "px_pre_max", "REAL"), ("auc_day", "px924", "REAL"), ("auc_day", "imb920", "REAL"),
              ("auc_day", "imb924", "REAL"), ("auc_day", "imb_max", "REAL"), ("auc_day", "imb_up", "INTEGER"),
              ("auc_day", "imb_steps", "INTEGER"), ("auc_day", "imb_fin", "REAL"), ("auc_day", "vg_pct", "REAL")]


def _migrate(c):
    """给旧库补列（CREATE TABLE IF NOT EXISTS 不会改已有表）。"""
    for table, col, decl in MIGRATIONS:
        cols = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
        if col not in cols:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")


def conn():
    path = config.S.db_path
    c = getattr(_local, "c", None)
    if c is None or getattr(_local, "path", None) != path:
        c = _connect(path)
        _local.c, _local.path = c, path
    if path not in _inited:
        with _init_lock:
            if path not in _inited:
                c.executescript(SCHEMA)
                _migrate(c)
                c.commit()
                _inited.add(path)
    return c


def reset_for_tests():
    c = getattr(_local, "c", None)
    if c is not None:
        c.close()
    _local.c = None
    _inited.clear()


@contextmanager
def tx():
    c = conn()
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise


def q(sql, args=()):
    return [dict(r) for r in conn().execute(sql, args).fetchall()]


def q1(sql, args=()):
    r = conn().execute(sql, args).fetchone()
    return dict(r) if r else None


def ex(sql, args=()):
    c = conn()
    cur = c.execute(sql, args)
    c.commit()
    return cur


def get_setting(key, default=None):
    r = q1("SELECT value FROM setting WHERE key=?", (key,))
    return json.loads(r["value"]) if r else default


def put_setting(key, value):
    ex("INSERT INTO setting(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
       (key, json.dumps(value, ensure_ascii=False)))


def get_cache(key, default=None):
    r = q1("SELECT value FROM cache WHERE key=?", (key,))
    return json.loads(r["value"]) if r else default


def put_cache(key, value):
    ex("INSERT INTO cache(key,value,updated_at) VALUES(?,?,datetime('now','localtime')) "
       "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
       (key, json.dumps(value, ensure_ascii=False)))
