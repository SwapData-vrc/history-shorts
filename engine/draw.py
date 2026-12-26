# card layout + text + overlays (PIL)
import re
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import numpy as np

W, H = 1080, 1920
WIN = (0, 600, 1080, 860)          # media window x,y,w,h
from pathlib import Path
FONTS = Path(__file__).resolve().parent.parent / 'fonts'   # bundled Inter (OFL), linux-safe
WINF = Path('C:/Windows/Fonts')
COL = dict(w=(255, 255, 255), y=(255, 214, 10), r=(255, 92, 92), g=(110, 220, 120),
           dim=(92, 92, 92), gray=(150, 150, 150), bg=(0, 0, 0))

FB, FS, FR = 'Inter-Bold.ttf', 'Inter-SemiBold.ttf', 'Inter-Regular.ttf'
_WIN = {FB: 'segoeuib.ttf', FS: 'seguisb.ttf', FR: 'segoeui.ttf'}
def font_path(name):
    p = FONTS / name
    return str(p if p.exists() else WINF / _WIN.get(name, name))   # fallback: segoe on windows
def font(name, size): return ImageFont.truetype(font_path(name), size)

# --- markup: "The [y:first flight] lasted [r:12 seconds]." -> [(word, colorkey)]
def parse(text):
    out = []
    for m in re.finditer(r'\[(\w):([^\]]+)\]|([^\[]+)', text):
        c, inner, plain = m.groups()
        for wd in (inner or plain).split():
            if out and not re.search(r'\w', wd): out[-1] = (out[-1][0] + wd, out[-1][1])  # glue punct
            else: out.append((wd, c or 'w'))
    return out

def layout(words, fnt, maxw, lh):
    # -> [(word, color, x, y)] centered lines, y relative
    d = ImageDraw.Draw(Image.new('L', (1, 1)))
    sp = d.textlength(' ', font=fnt)
    lines, cur, cw = [], [], 0
    for wd, c in words:
        w = d.textlength(wd, font=fnt)
        if cur and cw + sp + w > maxw: lines.append((cur, cw)); cur, cw = [], 0
        cw += (sp if cur else 0) + w; cur.append((wd, c, w))
    if cur: lines.append((cur, cw))
    out = []
    for i, (ln, lw) in enumerate(lines):
        x = (W - lw) / 2
        for wd, c, w in ln: out.append((wd, c, x, i * lh)); x += w + sp
    return out, len(lines) * lh

def lerp(a, b, t): return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))

# --- static chrome: header + footer rail
def avatar(sz):
    im = Image.new('RGBA', (sz * 4, sz * 4), (0, 0, 0, 0)); d = ImageDraw.Draw(im); s = sz * 4
    d.ellipse((0, 0, s - 1, s - 1), fill=(222, 170, 60))
    d.ellipse((s * .06, s * .06, s * .94, s * .94), fill=(28, 24, 20))
    # hourglass
    c, t, b, hw = s / 2, s * .24, s * .76, s * .2
    d.rectangle((c - hw - s * .04, t - s * .04, c + hw + s * .04, t), fill=(222, 170, 60))
    d.rectangle((c - hw - s * .04, b, c + hw + s * .04, b + s * .04), fill=(222, 170, 60))
    d.polygon([(c - hw, t), (c + hw, t), (c + s * .03, c), (c + hw, b), (c - hw, b), (c - s * .03, c)],
              outline=(240, 230, 210), width=int(s * .025))
    d.polygon([(c - hw * .55, b - s * .01), (c + hw * .55, b - s * .01), (c, b - s * .12)], fill=(222, 170, 60))
    d.polygon([(c - hw * .6, t + s * .07), (c + hw * .6, t + s * .07), (c, c - s * .03)], fill=(222, 170, 60))
    return im.resize((sz, sz), Image.LANCZOS)

def chrome(ch):
    im = Image.new('RGB', (W, H), COL['bg']); d = ImageDraw.Draw(im)
    av = 96; nf, hf = font(FB, 42), font(FR, 36)
    nw = max(d.textlength(ch['name'], font=nf), d.textlength(ch['handle'], font=hf))
    x0 = int((W - (av + 22 + nw)) / 2); y0 = 250
    im.paste(avatar(av), (x0, y0), avatar(av))
    d.text((x0 + av + 22, y0 + 2), ch['name'], font=nf, fill=COL['w'])
    d.text((x0 + av + 22, y0 + 52), ch['handle'], font=hf, fill=COL['gray'])
    return im

TXT_Y = 385; TXT_F = 46; TXT_LH = 62

def rail(d, years, active, prog):
    # timeline of beat years under the window
    if len(years) < 2: return
    y = WIN[1] + WIN[3] + 70; x0, x1 = 170, W - 170
    d.line((x0, y, x1, y), fill=(60, 60, 60), width=4)
    xs = [x0 + (x1 - x0) * i / (len(years) - 1) for i in range(len(years))]
    ax = xs[active] if active is not None else x0
    d.line((x0, y, ax, y), fill=COL['y'], width=4)
    f = font(FS, 34)
    for i, (x, yr) in enumerate(zip(xs, years)):
        on = active is not None and i <= active
        r = 13 if i == active else 9
        d.ellipse((x - r, y - r, x + r, y + r), fill=COL['y'] if on else (70, 70, 70))
        tw = d.textlength(str(yr), font=f)
        d.text((x - tw / 2, y + 22), str(yr), font=f, fill=COL['w'] if i == active else (110, 110, 110))

def stamp(d, text):
    f = font(FS, 30); tw = d.textlength(text, font=f)
    x, y = WIN[0] + 28, WIN[1] + 26
    d.rounded_rectangle((x, y, x + tw + 32, y + 50), 10, fill=(0, 0, 0))
    d.text((x + 16, y + 6), text, font=f, fill=COL['w'])

# --- media fx
_vig = None
def vignette():
    global _vig
    if _vig is None:
        w, h = WIN[2], WIN[3]
        yy, xx = np.mgrid[0:h, 0:w]
        r = np.sqrt(((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2)
        _vig = np.clip(1.15 - 0.45 * r ** 2, 0.45, 1.0)[..., None].astype(np.float32)
    return _vig

_rng = np.random.default_rng(7)
_grain = [(_rng.standard_normal((WIN[3] // 2, WIN[2] // 2)) * 9).astype(np.float32) for _ in range(6)]
def archival(a, i):
    g = a.astype(np.float32) @ np.array([.299, .587, .114], np.float32)
    g = (g - 128) * 1.12 + 128
    n = np.kron(_grain[i % 6], np.ones((2, 2), np.float32))
    g = np.clip(g + n, 0, 255)[..., None] * vignette()
    return np.repeat(np.clip(g, 0, 255), 3, 2).astype(np.uint8)

def bars(im, items, t):
    # scale comparison over a dimmed bg. items: [{label, value, color}]
    d = ImageDraw.Draw(im); vmax = max(x['value'] for x in items)
    f, fv = font(FS, 40), font(FB, 56)
    y = 240 - (len(items) - 2) * 90; maxw = WIN[2] - 160
    for k, it in enumerate(items):
        p = min(1, max(0, (t - .15 - k * .7) / .7)); p = 1 - (1 - p) ** 3
        w = maxw * it['value'] / vmax * p; c = COL[it.get('color', 'y')]
        d.text((80, y), it['label'], font=f, fill=COL['w'])
        d.rounded_rectangle((80, y + 62, 80 + max(w, 8), y + 132), 12, fill=c)
        if p > .05:
            v = f"{int(it['value'] * p)} {it.get('unit', 'ft')}"
            d.text((80 + max(w, 8) + 18 if p < .6 else 100, y + 64), v, font=fv,
                   fill=COL['w'] if p < .6 else (0, 0, 0))
        y += 230

def quiz(im, opts, answer, t, reveal, countdown):
    d = ImageDraw.Draw(im); f = font(FB, 64)
    pw, ph, gap = 440, 140, 40
    x = (WIN[2] - (pw * len(opts) + gap * (len(opts) - 1))) / 2; y = WIN[3] - ph - 90
    for i, o in enumerate(opts):
        ok = i == answer
        if reveal is None: fill, tc = (255, 255, 255), (0, 0, 0)
        else:
            p = min(1, reveal / .25)
            fill = lerp((255, 255, 255), COL['g'] if ok else (60, 60, 60), p)
            tc = (0, 0, 0) if ok else lerp((0, 0, 0), (140, 140, 140), p)
        d.rounded_rectangle((x, y, x + pw, y + ph), 28, fill=fill)
        fs = 64
        while d.textlength(o, font=font(FB, fs)) > pw - 40 and fs > 30: fs -= 4
        ff = font(FB, fs); tw = d.textlength(o, font=ff)
        d.text((x + (pw - tw) / 2, y + (ph - fs * 1.3) / 2), o, font=ff, fill=tc)
        x += pw + gap
    if countdown is not None and countdown > 0:
        n = int(np.ceil(countdown)); fr = countdown - (n - 1)
        fc = font(FB, int(150 + 60 * fr))
        s = str(n); tw = d.textlength(s, font=fc)
        d.text(((WIN[2] - tw) / 2, 120 - 30 * fr), s, font=fc, fill=COL['y'], stroke_width=6, stroke_fill=(0, 0, 0))
