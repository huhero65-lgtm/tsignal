"""每日大盘复盘：盘后定时任务写的公众号式文章（2026-12-01 起）。

来源：定时任务“A股每日盘后复盘（邮件）”写完文章后写进 Supabase 表 tsignal_articles（2026-12-04 起；定时任务
没有 GitHub 权限，原来提交到 reviews 分支的办法一直没成功），服务器每 5 分钟取回存到 TSIGNAL_REVIEW_DIR（见 app/feed.py）。
管理员也可以用 POST /api/admin/review 直接上传或覆盖一篇。

这里只做三件事：列出有哪些日期、取标题、把约定的排版转成 HTML。约定的排版：
第一行标题，空行分段，“▍”开头是小标题，整行【】是重点句，“·”开头是清单，“数据说明”之后是小字。
文章是外部写的文本，一律先转义再加标签，不信任其中的任何 HTML。
"""
import html
import os
import re
from pathlib import Path

from . import config

NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.md$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PREFIX_RE = re.compile(r"^【\s*A股复盘\s*\d{4}-\d{2}-\d{2}\s*】\s*")
MAX_BYTES = 200_000


def folder():
    return Path(config.S.review_dir)


def _path(date):
    if not DATE_RE.match(date or ""):
        raise ValueError("日期格式应为 YYYY-MM-DD")
    return folder() / f"{date}.md"


def dates(limit=250):
    """有复盘的日期，新的在前。"""
    f = folder()
    if not f.is_dir():
        return []
    ds = sorted((m.group(1) for p in f.iterdir() if (m := NAME_RE.match(p.name))), reverse=True)
    return ds[:limit]


def _clean_title(s):
    s = s.strip().lstrip("#").strip()
    s = PREFIX_RE.sub("", s)
    s = re.sub(r"^(标题|题目)\s*[:：]\s*", "", s)
    return s.strip()


def parse(text):
    """返回 (标题, 正文行列表)。标题取第一行非空文字（去掉“【A股复盘 日期】”前缀和 # 号）。"""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    i = 0
    title = ""
    while i < len(lines) and not title:
        if lines[i].strip():
            title = _clean_title(lines[i])
        i += 1
    return title, lines[i:]


def _inline(s):
    s = html.escape(s, quote=False)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"(【[^【】]{1,80}】)", r"<b class='hl'>\1</b>", s)
    return s


_LIST = re.compile(r"^(?:·|•|・|-\s|\*\s)\s*")
_HEAD = re.compile(r"^(?:▍|#{1,4}\s+)\s*")


def render(body_lines):
    """正文行 → HTML（只生成 h3 / p / ul / li / b 几种标签）。"""
    out, ul, para = [], [], []
    fine = False                 # “数据说明”之后用小字

    def flush_para():
        if para:
            cls = " class='fine'" if fine else ""
            out.append(f"<p{cls}>" + "<br>".join(para) + "</p>")
            para.clear()

    def flush_ul():
        if ul:
            cls = " class='fine'" if fine else ""
            out.append(f"<ul{cls}>" + "".join(f"<li>{x}</li>" for x in ul) + "</ul>")
            ul.clear()

    for raw in body_lines:
        s = raw.strip()
        if not s:
            flush_para(); flush_ul()
            continue
        if _HEAD.match(s):
            flush_para(); flush_ul()
            h = _HEAD.sub("", s)
            if h.startswith("数据说明"):
                fine = True
            cls = " class='fine'" if fine else ""
            out.append(f"<h3{cls}>{_inline(h)}</h3>")
            continue
        if s.startswith("本文为个人复盘记录"):
            flush_para(); flush_ul()
            out.append(f"<p class='note'>{_inline(s)}</p>")
            continue
        if _LIST.match(s):
            flush_para()
            ul.append(_inline(_LIST.sub("", s)))
            continue
        flush_ul()
        if not para and s.startswith("数据说明"):
            fine = True
        if not para and s.startswith("【") and s.endswith("】") and s.count("【") == 1:
            out.append(f"<p class='key'>{_inline(s)}</p>")
            continue
        para.append(_inline(s))
    flush_para(); flush_ul()
    return "\n".join(out)


def image_path(date):
    """复盘长图（GitHub 工作流用 Chrome 渲染后拷到服务器，和文章放在一起）。"""
    return _path(date).with_suffix(".jpg")


def lead_of(body_lines, limit=160):
    """导语：正文第一段（不是小标题、清单、重点句），推送时放在图片前面。"""
    para = []
    for raw in body_lines:
        s = raw.strip()
        if not s:
            if para:
                break
            continue
        if _HEAD.match(s) or _LIST.match(s) or (s.startswith("【") and s.endswith("】")):
            if para:
                break
            continue
        para.append(s)
    t = "".join(para)
    return t if len(t) <= limit else t[:limit - 1] + "…"


def title_of(date):
    try:
        with open(_path(date), encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.strip():
                    return _clean_title(line)
    except OSError:
        pass
    return ""


def load(date):
    p = _path(date)
    if not p.is_file():
        return None
    text = p.read_text(encoding="utf-8", errors="replace")
    title, body = parse(text)
    chars = len(re.sub(r"\s", "", "\n".join(body)))
    return {"date": date, "title": title, "html": render(body), "chars": chars,
            "updated_at": int(p.stat().st_mtime)}


def save(date, text):
    """写入（同一天覆盖）。先写临时文件再改名，读的一方不会读到半篇。"""
    p = _path(date)
    text = (text or "").replace("\r\n", "\n").strip() + "\n"
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise ValueError("文章太长")
    if not parse(text)[0]:
        raise ValueError("文章是空的")
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)
    return p
