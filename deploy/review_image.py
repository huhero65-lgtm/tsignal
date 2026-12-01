"""把一篇大盘复盘渲染成手机长图（JPG），供企业微信群推送。GitHub 工作流“同步大盘复盘”调用：

  python deploy/review_image.py reviews/2026-12-01.md out/2026-12-01.jpg

排版和网站“每日大盘复盘”页一致（复用 app/reviews.py 的解析和转 HTML）。用本机 Chrome 截全页；
群机器人图片上限 2MB，超了就降清晰度重截。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import reviews  # noqa: E402

CSS = """
*{box-sizing:border-box} body{margin:0;background:#F6F6F4;font-family:"Noto Sans CJK SC","PingFang SC","Microsoft YaHei",sans-serif}
.wrap{width:750px;padding:28px 26px 30px}
.card{background:#FFF;border-radius:16px;padding:30px 32px 26px;border:1px solid #E4E4E0}
.tag{font-size:13px;color:#1D4ED8;font-weight:700;letter-spacing:.05em}
h1{font-size:27px;line-height:1.45;margin:8px 0 6px;color:#1A1A1A}
.meta{font-size:14px;color:#5F6368;margin-bottom:20px}
.body{font-size:18px;line-height:1.85;color:#222}
.body h3{font-size:19px;margin:26px 0 8px;padding-left:10px;border-left:5px solid #1D4ED8;line-height:1.5}
.body p{margin:0 0 12px}
.body p.key{background:#FEF7E0;border-left:4px solid #B26A00;border-radius:8px;padding:10px 14px;font-weight:700}
.body b.hl{font-weight:700}
.body ul{margin:0 0 12px;padding-left:1.3em} .body li{margin:2px 0}
.body .fine{font-size:14px;line-height:1.7;color:#5F6368}
.body h3.fine{border-left-color:#C9C9C2;color:#5F6368;font-size:15px}
.body p.note{font-size:13px;color:#5F6368;text-align:center;margin-top:18px}
.foot{font-size:12px;color:#9AA0A6;text-align:center;margin-top:14px}
"""


def html_of(md_path):
    date = Path(md_path).stem
    text = Path(md_path).read_text(encoding="utf-8", errors="replace")
    title, body = reviews.parse(text)
    import html
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>{CSS}</style></head><body>
<div class="wrap"><div class="card"><div class="tag">每日大盘复盘 · {date}</div><h1>{html.escape(title)}</h1>
<div class="meta">A股盘后复盘 · 个人复盘记录，不构成投资建议</div><div class="body">{reviews.render(body)}</div></div>
<div class="foot">做T信号 · 每日大盘复盘</div></div></body></html>"""


def main(md_path, out_path, chrome="/usr/bin/google-chrome"):
    from playwright.sync_api import sync_playwright
    page_html = html_of(md_path)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=chrome, args=["--no-sandbox"])
        for scale, q in ((2, 82), (2, 65), (1.5, 70), (1.2, 65)):
            pg = b.new_page(viewport={"width": 750, "height": 1000}, device_scale_factor=scale)
            pg.set_content(page_html, wait_until="load")
            pg.screenshot(path=out_path, full_page=True, type="jpeg", quality=q)
            pg.close()
            size = Path(out_path).stat().st_size
            if size <= 1_900_000:
                break
        b.close()
    print(f"{out_path} {size // 1024} KB")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
