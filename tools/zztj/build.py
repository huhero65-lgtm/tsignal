"""《资治通鉴》学习版：正文（vols.json，来源和校补见 text/）+ 导读 + 名篇 + 词典 → site/books/zztj/。
  python tools/zztj/build.py              改了导读、名篇、词典或 reader.html 后重新生成（正文直接用 v/*.json）
  python tools/zztj/build.py <vols.json>  正文也重做
"""
import json
import re
import sys
from pathlib import Path

from opencc import OpenCC

HERE = Path(__file__).resolve().parent; ROOT = HERE.parents[1]; OUT = ROOT / "site/books/zztj"
sys.path.insert(0, str(HERE))
import ref  # noqa: E402
from stories import S  # noqa: E402

s2t = OpenCC("s2t"); M = {}


def bmp(s):
    """手机和电脑常缺的扩展区简化字，换回常见字体都有的繁体写法（𪟝 → 勣）。"""
    for c in set(s):
        if ord(c) > 0xFFFF and c not in M:
            t = s2t.convert(c); M[c] = t if len(t) == 1 and ord(t) <= 0xFFFF else c
    return "".join(M.get(c, c) for c in s)


if len(sys.argv) > 1:
    W = json.loads(Path(sys.argv[1]).read_text())
else:
    ji = [v[0] for v in json.loads((OUT / "meta.json").read_text())["vols"]]
    W = [{"n": n, "ji": ji[n - 1], "ys": [{"y": y[0], "lab": y[1], "gz": y[2], "p": y[4]} for y in json.loads((OUT / f"v/{n}.json").read_text())["ys"]]} for n in range(1, 295)]
guide = {}
for f in ("guide1.txt", "guide2.txt"):
    for line in (HERE / f).read_text().strip().split("\n"):
        n, t, g, k = line.split("|"); guide[int(n)] = (bmp(t), bmp(g), [bmp(x) for x in k.split(",")])
(OUT / "v").mkdir(parents=True, exist_ok=True); vols, years, flat = [], [], {}
for v in W:
    n = v["n"]; ys, pid, ps = [], 0, []
    for z in v["ys"]:
        p = [bmp(x) for x in z["p"]]; lab = z.get("lab") or z["ru"] + ((" " if z["era"] and len(z["era"]) > 1 else "") + z["era"]) + z["num"] + "年"
        ys.append([z["y"], bmp(lab), z["gz"], pid, p]); ps += p; pid += len(p); years.append([z["y"], n, ys[-1][3]])
    flat[n] = ps; t, g, ks = guide[n]; kk = []
    for k in ks:
        a, b = (k.split("=") + [k])[:2] if "=" in k else (k, k)
        kk.append([a, next(i for i, p in enumerate(ps) if b in p)])
    (OUT / f"v/{n}.json").write_text(json.dumps({"n": n, "ys": ys}, ensure_ascii=False, separators=(",", ":")))
    vols.append([v["ji"], t, g, kk, ys[0][0], ys[-1][0], sum(map(len, ps))])
st = []
for v, t, bg, seg, see in S:
    o = []
    for a, b, w in seg:
        a, b = bmp(a), bmp(b); i = next(i for i, p in enumerate(flat[v]) if a in p and b in p[p.find(a):]); p = flat[v][i]; k = p.find(a); o.append([p[k:p.find(b, k) + len(b)], bmp(w), i])
    st.append([v, t, bmp(bg), o, bmp(see)])
meta = {"vols": vols, "years": years, "eras": [list(e) for e in ref.ERAS], "how": ref.HOW, "stories": st, "gloss": ref.GLOSS}
(OUT / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, separators=(",", ":")))
(OUT / "index.html").write_text((HERE / "reader.html").read_text())
(OUT / "book.json").write_text(json.dumps({"id": "zztj", "title": "资治通鉴", "source": "司马光等编；正文为公有领域原文（殆知阁标点本为底，据四库本、另一标点本校补），导读、白话、词典为本站自写", "chapters": [{"id": f"e{i + 1}", "title": e[0]} for i, e in enumerate(ref.ERAS)]}, ensure_ascii=False, indent=1))
print(len(vols), len(years), sum(v[6] for v in vols), "仍在扩展区", sorted({c for p in flat.values() for x in p for c in x if ord(c) > 0xFFFF}), (OUT / "meta.json").stat().st_size)
