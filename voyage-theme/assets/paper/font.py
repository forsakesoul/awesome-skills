"""按页面文案重裁手写体子集，输出 site-hand.woff2 和字符表 hand.txt。

用法：python font.py Yozai-Medium.ttf [页面.html ...]，页面默认为上一级的 paper.html。
需要 fonttools 和 brotli。字体原件见 https://github.com/lxgw/yozai-font 。
"""
import html
import pathlib
import re
import string
import sys

from fontTools import subset
from fontTools.ttLib import TTFont

here = pathlib.Path(__file__).resolve().parent
if len(sys.argv) < 2:
    sys.exit(__doc__)
pages = [pathlib.Path(p) for p in sys.argv[2:]] or [here.parent / 'paper.html']

chars = set(string.ascii_letters + string.digits + string.punctuation + ' 　…—·“”‘’，。、；：？！（）《》↑→←↗×÷≈−')
for page in pages:
    text = re.sub(r'<(script|style)\b.*?</\1>|<!--.*?-->', ' ', page.read_text(encoding='utf-8'), flags=re.S)
    chars |= set(html.unescape(re.sub(r'<[^>]*>', ' ', text)))
chars = ''.join(sorted(c for c in chars if c.isprintable()))
(here / 'hand.txt').write_text(chars + '\n', encoding='utf-8')

options = subset.Options(flavor='woff2', name_IDs=['*'], layout_features=['*'])
font = TTFont(sys.argv[1], recalcTimestamp=False)
subsetter = subset.Subsetter(options)
subsetter.populate(text=chars)
subsetter.subset(font)
# 子集是修改版，按 OFL 改名，不能沿用保留字体名
names = {2: 'Regular', 17: 'Regular', 22: 'Regular', 6: 'SiteHand-Medium'}
for record in font['name'].names:
    if record.nameID in (1, 3, 4, 6, 16, 17, 18, 21, 22):
        record.string = names.get(record.nameID, 'Site Hand')
subset.save_font(font, here / 'site-hand.woff2', options)
missing = sorted(set(chars) - {chr(code) for code in font.getBestCmap()})
print(len(chars), 'characters; not in the source font:', ''.join(missing) or 'none')
