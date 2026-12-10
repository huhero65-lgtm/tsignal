"""把 claude.ai 版学习页转成学习站版本：去掉国内打不开的谷歌字体，加上手机主屏幕图标等标签。
用法：python3 deploy/build_book.py <claude版index.html> site/books/<书id>/index.html"""
import sys
src, dst = sys.argv[1], sys.argv[2]
s = open(src, encoding='utf-8').read()
for l in ['<link rel="preconnect" href="https://fonts.googleapis.com">\n',
          '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n']:
    s = s.replace(l, '')
import re
s = re.sub(r'<link href="https://fonts\.googleapis\.com/[^"]*" rel="stylesheet">\n', '', s)
assert 'fonts.googleapis.com' not in s
tags = ('<link rel="manifest" href="/manifest.webmanifest" crossorigin="use-credentials">\n'
        '<link rel="icon" href="/icon-192.png" type="image/png">\n'
        '<link rel="apple-touch-icon" href="/apple-touch-icon.png">\n'
        '<meta name="theme-color" content="#c3161d">\n'
        '<meta name="apple-mobile-web-app-title" content="学习站">\n')
if 'rel="manifest"' not in s:
    i = s.index('<meta name="claude:search"'); j = s.index('>', i) + 2
    s = s[:j] + tags + s[j:]
open(dst, 'w', encoding='utf-8').write(s)
print('built', dst, len(s))
