"""重新生成木板、纸纤维和撕边：python textures.py [输出目录]，默认写到本目录。需要 numpy 和 Pillow。"""
import math
import pathlib
import sys

import numpy as np
from PIL import Image, ImageDraw

out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else __file__)
out = out if out.is_dir() else out.parent
r = np.random.default_rng(7)


def noise(n, s):
    f = np.fft.fftfreq(n)
    g = np.exp(-2 * (math.pi * s) ** 2 * (f[:, None] ** 2 + f[None] ** 2))
    a = np.real(np.fft.ifft2(np.fft.fft2(r.standard_normal((n, n))) * g))
    return a / a.std()


S = 3
# 软木板
n = 640
light = noise(n, .7) * 4.5 + noise(n, 2.2) * 4 + noise(n, 9) * 3.2
base = np.array([184, 139, 94.])[None, None] + light[..., None] * np.array([1, .92, .8])
layer = Image.new('RGBA', (n * S, n * S), (0, 0, 0, 0))
d = ImageDraw.Draw(layer)
for _ in range(1500):
    x, y = r.uniform(0, n, 2)
    a = r.uniform(0, math.pi)
    length = r.gamma(2, 1.5) + 1
    w = length * r.uniform(.35, .8)
    k = r.random()
    c = (96, 62, 34, int(r.uniform(50, 130))) if k < .5 else (222, 182, 134, int(r.uniform(60, 140))) if k < .9 else (62, 38, 22, int(r.uniform(90, 160)))
    q = [(length * math.cos(t) * r.uniform(.6, 1.15), w * math.sin(t) * r.uniform(.6, 1.15)) for t in np.linspace(0, 2 * math.pi, 8)[:-1]]
    for ox in (-n, 0, n):
        for oy in (-n, 0, n):
            if -12 < x + ox < n + 12 and -12 < y + oy < n + 12:
                d.polygon([((x + ox + u * math.cos(a) - v * math.sin(a)) * S, (y + oy + u * math.sin(a) + v * math.cos(a)) * S) for u, v in q], fill=c)
cork = Image.fromarray(base.clip(0, 255).astype('uint8')).convert('RGBA')
cork.alpha_composite(layer.resize((n, n), Image.LANCZOS))
cork.convert('RGB').save(out / 'cork.webp', quality=72, method=6)
# 纸纤维
n = 520
layer = Image.new('RGBA', (n * S, n * S), (120, 92, 58, 0))
d = ImageDraw.Draw(layer)
for _ in range(330):
    x, y = r.uniform(0, n, 2)
    a = r.uniform(0, 2 * math.pi)
    length = r.uniform(6, 26)
    curl = r.uniform(-.09, .09)
    points, u, v = [], x, y
    for _step in range(int(length)):
        points.append((u, v))
        u += math.cos(a)
        v += math.sin(a)
        a += curl
    c = (120, 92, 58, int(r.uniform(16, 50))) if r.random() < .72 else (255, 255, 255, int(r.uniform(60, 130)))
    for ox in (-n, 0, n):
        for oy in (-n, 0, n):
            d.line([((g + ox) * S, (h + oy) * S) for g, h in points], fill=c, width=2 if r.random() < .7 else 3)
fibres = np.array(layer.resize((n, n), Image.LANCZOS)).astype(float)
grain = noise(n, .6) * 3 + noise(n, 14) * 2.2
grain = grain - grain.min()
alpha = fibres[..., 3:] / 255
under = ((grain / grain.max() * 15)[..., None] / 255) * (1 - alpha)
total = alpha + under
rgb = (fibres[..., :3] * alpha + np.array([120, 92, 58.]) * under) / np.maximum(total, 1e-6)
Image.fromarray(np.concatenate([rgb, total * 255], 2).clip(0, 255).astype('uint8')).save(out / 'fiber.webp', quality=60, alpha_quality=70, method=6)
# 夜间纤维：由浅色纤维换色
dark = np.array(Image.open(out / 'fiber.webp').convert('RGBA')).astype(float)
faded = np.clip(dark[..., 3] - 13, 0, None) * .34
dark[..., :3] = [225, 200, 165]
dark[..., 3] = faded
Image.fromarray(dark.astype('uint8')).save(out / 'fiber-d.webp', quality=50, alpha_quality=60, method=6)


# 撕边
def torn(w, h, seed):
    q = np.random.default_rng(seed)
    x, points, y = 0, [], h * .5
    while x < w:
        points.append((x, y))
        x += q.uniform(5, 19)
        y = min(h - 1, max(2, y + q.uniform(-3.4, 3.4)))
    y0 = points[0][1]
    points[-1] = (points[-1][0], (points[-1][1] + y0) / 2)
    points.append((w, y0))
    path = ''.join(f'L{a:.0f} {b:.1f}' for a, b in reversed(points))
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}"><path d="M0 0H{w}V{y0:.1f}{path}Z"/></svg>'


(out / 'torn.svg').write_text(torn(1100, 14, 3))
