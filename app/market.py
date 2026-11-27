"""代码规范化、板块判断、交易日历、北京时间。"""
import datetime as dt
import re
from zoneinfo import ZoneInfo

from . import config

TZ = ZoneInfo("Asia/Shanghai")


def now():
    n = dt.datetime.now(TZ)
    if config.S.today_override:
        d = dt.date.fromisoformat(config.S.today_override)
        n = n.replace(year=d.year, month=d.month, day=d.day)
    return n


def today():
    return now().date()


def to_symbol(code):
    """'600519' / 'sh600519' / '600519.SH' → '600519.SH'。无法识别返回 None。"""
    s = str(code).strip().upper()
    m = re.fullmatch(r"(\d{6})\.(SH|SZ|BJ)", s)
    if m:
        return s
    m = re.fullmatch(r"(SH|SZ|BJ)(\d{6})", s)
    if m:
        return f"{m.group(2)}.{m.group(1)}"
    if re.fullmatch(r"\d{6}", s):
        if s.startswith("92"):
            return s + ".BJ"
        if s[0] in "69" or s.startswith("5"):
            return s + ".SH"
        if s[0] in "03" or s.startswith("1"):
            return s + ".SZ"
        if s[0] in "48":
            return s + ".BJ"
    return None


def code_of(symbol):
    return symbol.split(".")[0]


def unverified_reason(symbol, list_date=None):
    """回测没覆盖的标的：照常算分和提示，只标“未验证”。返回原因或 None。"""
    code, ex = symbol.split(".")
    if ex == "BJ":
        return "北交所"
    if code.startswith(("688", "689")):
        return "科创板"
    if code.startswith(("5", "15", "16", "18")):
        return "ETF / 基金"
    if code.startswith("301"):
        return "创业板注册制后上市"
    if list_date:
        if list_date > "2015-12-31":
            return "2015 年后上市"
        if code.startswith("300") and list_date >= "2020-08-24":
            return "创业板注册制后上市"
    return None


def is_trading_day(d=None):
    d = d or today()
    if d.weekday() >= 5:
        return False
    try:
        import chinese_calendar
        return not chinese_calendar.is_holiday(d)
    except (ImportError, NotImplementedError):
        return True   # 日历未覆盖的年份按工作日处理；收盘任务另有“当天无数据”告警兜底


def prev_trading_day(d, n=1):
    while n > 0:
        d -= dt.timedelta(days=1)
        if is_trading_day(d):
            n -= 1
    return d


def trading_days_back(d, n):
    """d 往前第 n 个交易日的日期（粗略用于确定回放起点和取数区间）。"""
    return prev_trading_day(d, n)


def elapsed_trading_fraction(t=None):
    """当前时刻占全天 240 分钟交易时间的比例，用于把盘中成交额换算成全天估计。"""
    t = t or now()
    m = t.hour * 60 + t.minute
    am = max(0, min(m, 11 * 60 + 30) - (9 * 60 + 30))
    pm = max(0, min(m, 15 * 60) - 13 * 60)
    return max((am + pm) / 240.0, 1 / 240.0)
