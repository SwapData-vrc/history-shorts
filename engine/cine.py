# cinematic city edit renderer: no voice, music-led, cuts on the beat
# spec json: {title, channel, music_track, media{k: src | {'chunk': path, ...}}, parts[...], description, sources}
#   part: {beats, media:[keys], bw?, cut?, flash?, texts:[{t, kind: hook|title|sub|label|num, v?, at?}]}
import json, re, subprocess
from pathlib import Path
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont
from . import draw as D, media, music
from .voice import FF

W, H, FPS = 1080, 1920, 30
SR = 44100
ANTON = str(D.FONTS / 'Anton-Regular.ttf')
INTER_B, INTER_S = str(D.FONTS / 'Inter-Bold.ttf'), str(D.FONTS / 'Inter-SemiBold.ttf')
GOLD, WHITE = (255, 214, 140), (255, 255, 255)
VIDEO = ('.mp4', '.webm', '.ogv', '.mov')

# ---------- music: start at the main melody, beat grid from there
def load_music(path):
    raw = subprocess.run([FF, '-loglevel', 'error', '-i', str(path), '-f', 'f32le', '-ac', '1', '-ar', '22050', '-'],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)

def pick_start(a, sr=22050, need=20):
    # first point where the track is near full energy (skip quiet intro)
    hop = sr // 10; n = len(a) // hop
    e = np.sqrt((a[:n * hop].reshape(n, hop) ** 2).mean(1))
    e = np.convolve(e, np.ones(20) / 20, 'same')
    ok = np.where(e >= np.percentile(e, 90) * .7)[0]
    s = (ok[0] / 10 - 1.5) if len(ok) else 0
    return float(max(0, min(s, len(a) / sr - need - 1)))

def grid_at(a, start, n_sec, sr=22050):
    # beat times (relative to start): onset env + autocorr tempo (70-160 bpm) + phase
    seg = a[int(start * sr):int((start + max(n_sec, 20)) * sr)]
    hop = 512; fr = len(seg) // hop
    e = np.sqrt((seg[:fr * hop].reshape(fr, hop) ** 2).mean(1))
    on = np.maximum(0, np.diff(e, prepend=e[0])); on -= on.mean()
    fps = sr / hop
    lags = np.arange(int(fps * 60 / 160), int(fps * 60 / 70))
    ac = np.array([np.dot(on[:-l], on[l:]) for l in lags])
    period = lags[ac.argmax()] / fps
    k = int(period * fps)
    phase = max(range(k), key=lambda p: on[p::k].sum()) / fps
    return phase, period

# ---------- sources -> full-frame (H,W,3) float32
class CPhoto:
    def __init__(s, path):
        s.im = Image.open(path).convert('RGB')
        sc = 2150 / min(s.im.height, s.im.width * H / W)   # crop area ~1.1x output -> sharp + cheap resize
        if sc < 1: s.im = s.im.resize((int(s.im.width * sc), int(s.im.height * sc)), Image.LANCZOS)
        s.n = 0
    def shot(s, d):
        s.n += 1; iw, ih = s.im.size
        cw = min(iw, ih * W / H); ch = cw * H / W
        pans = [(.5, .5, .5, .5), (.35, .5, .65, .5), (.65, .5, .35, .5), (.5, .6, .5, .4)]
        x0, y0, x1, y1 = pans[s.n % 4]
        return dict(d=d, cw=cw, ch=ch, p=(x0, y0, x1, y1), zin=s.n % 2 == 0)
    def frame(s, st, t):
        u = min(1, t / max(st['d'], .1)); iw, ih = s.im.size
        z = 1.04 + .07 * u if st['zin'] else 1.11 - .07 * u
        cw, ch = st['cw'] / z, st['ch'] / z; x0, y0, x1, y1 = st['p']
        cx = (x0 + (x1 - x0) * u) * iw; cy = (y0 + (y1 - y0) * u) * ih
        l = max(0, min(cx - cw / 2, iw - cw)); t_ = max(0, min(cy - ch / 2, ih - ch))
        return s.im.resize((W, H), Image.BICUBIC, box=(l, t_, l + cw, t_ + ch))

class CClip:
    # pre-cut 1080x1920 chunk. plays real time, slow push-in
    def __init__(s, path):
        s.path = path; s.L = vdur(path); s.next = 0; s.p = None; s.n = 0
    def shot(s, d):
        if s.p: s.p.kill()
        if s.next + d > s.L - .1: s.next = 0
        start = s.next; s.next += d + .3; s.n += 1
        s.p = subprocess.Popen([FF, '-loglevel', 'error', '-ss', f'{start:.2f}', '-i', s.path, '-t', f'{d + .5:.2f}', '-an',
                                '-vf', f'scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS}',
                                '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE)
        s.last = None
        return dict(d=d, zin=s.n % 2 == 1)
    def frame(s, st, t):
        b = s.p.stdout.read(W * H * 3)
        if len(b) == W * H * 3: s.last = np.frombuffer(b, np.uint8).reshape(H, W, 3)
        im = Image.fromarray(s.last) if s.last is not None else Image.new('RGB', (W, H))
        u = min(1, t / max(st['d'], .1)); z = 1 + .05 * u if st['zin'] else 1.05 - .05 * u
        if z > 1.003:
            cw, ch = W / z, H / z
            im = im.resize((W, H), Image.BILINEAR, box=((W - cw) / 2, (H - ch) / 2, (W + cw) / 2, (H + ch) / 2))
        return im
    def close(s):
        if s.p: s.p.kill()

def vdur(p):
    out = subprocess.run([FF, '-i', p], capture_output=True, text=True).stderr
    m = re.search(r'Duration: (\d+):(\d+):([\d.]+)', out)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0

# ---------- text: letter-spaced, soft shadow
def spaced(text, path, size, track=0., fill=WHITE, shadow=.75):
    f = ImageFont.truetype(path, size); tr = size * track
    ws = [f.getlength(c) for c in text]; tw = int(sum(ws) + tr * (len(text) - 1)) + 2
    asc, desc = f.getmetrics(); pad = int(size * .5)
    im = Image.new('RGBA', (tw + pad * 2, asc + desc + pad * 2), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    x = pad
    for c, w in zip(text, ws): d.text((x, pad), c, font=f, fill=fill + (255,)); x += w + tr
    a = im.split()[3]
    sh = Image.new('RGBA', im.size, (0, 0, 0, 0)); sh.putalpha(a.filter(ImageFilter.GaussianBlur(size * .12)).point(lambda v: int(v * shadow)))
    out = Image.alpha_composite(sh, im)
    return out

def fit_lines(text, path, size, track, maxw=980, wrap=True):
    # wrap words so each line fits; shrink if one word is too wide
    words = text.split(' ') if wrap else [text]; lines = []; cur = ''
    f = ImageFont.truetype(path, size)
    width = lambda s: f.getlength(s) + size * track * (len(s) - 1)
    for w in words:
        if cur and width(cur + ' ' + w) > maxw: lines.append(cur); cur = w
        else: cur = (cur + ' ' + w).strip()
    if cur: lines.append(cur)
    if max(width(l) for l in lines) > maxw: return fit_lines(text, path, int(size * .9), track, maxw, wrap)
    return lines, size

def text_block(text, kind):
    # -> RGBA block for a text kind
    if kind == 'hook': path, size, track, fill = INTER_S, 54, 0, WHITE
    elif kind == 'title': path, size, track, fill = ANTON, 190, .06, WHITE; text = text.upper()
    elif kind == 'big': path, size, track, fill = ANTON, 128, .04, WHITE; text = text.upper()
    elif kind == 'sub': path, size, track, fill = INTER_B, 50, .22, GOLD; text = text.upper()
    elif kind == 'label': path, size, track, fill = INTER_B, 58, .18, WHITE; text = text.upper()
    else: path, size, track, fill = ANTON, 170, .02, GOLD
    lines, size = fit_lines(text, path, size, track, 1000 if kind == 'num' else 960, kind != 'num')
    ims = [spaced(l, path, size, track, fill) for l in lines]
    lh = int(size * (1.05 if kind in ('title', 'num', 'big') else 1.25)); pad = ims[0].height - lh
    out = Image.new('RGBA', (max(i.width for i in ims), lh * len(ims) + pad), (0, 0, 0, 0))
    for i, im in enumerate(ims): out.alpha_composite(im, ((out.width - im.width) // 2, i * lh))
    return out

Y = {'hook': 880, 'title': 860, 'sub': 1020, 'label': 790, 'num': 910, 'big': 900}

def money(v, like=None):
    # 543.3e9 -> '$543 BILLION'; 27.72e12 -> '$27.7 TRILLION'. like: format in the unit of the final value
    ref = like or v
    if ref >= 1e12: return f'${v / 1e12:.1f} TRILLION'
    if ref >= 1e9: return f'${v / 1e9:,.0f} BILLION' if ref >= 1e11 else f'${v / 1e9:.1f} BILLION'
    return f'${v / 1e6:,.0f} MILLION'

# ---------- grade
def luts():
    x = np.arange(256) / 255.
    s = np.clip((x - .5) * 1.14 + .5, 0, 1); s = s * s * (3 - 2 * s) * .35 + s * .65   # contrast s-curve
    r = np.clip(s + .045 * x ** 1.5 - .02 * (1 - x) ** 3, 0, 1)    # warm highs
    g = np.clip(s + .005, 0, 1)
    b = np.clip(s + .06 * (1 - x) ** 2 - .035 * x ** 2, 0, 1)      # teal lows
    return sum((list(np.round(c * 255).astype(int)) for c in (r, g, b)), [])   # 768-entry table for Image.point

def render(topic_path, out_dir='out'):
    T = json.loads(Path(topic_path).read_text(encoding='utf-8'))
    slug = Path(topic_path).stem; out = Path(out_dir); out.mkdir(exist_ok=True)

    mp, mcredit = music.pick(slug, [T.get('music_track')] + T.get('music_alt', []))
    if not mp: raise SystemExit('no music')
    a = load_music(mp)
    s0 = pick_start(a, need=sum(p['beats'] for p in T['parts']) * .7 + 2)
    phase, period = grid_at(a, s0, 30)
    while period < .4: period *= 2          # fast tempo -> count half-time
    if period > .6:                          # slow tempo -> fewer beats per part, keep it ~18s
        for p in T['parts']: p['beats'] = max(2, round(p['beats'] * .75)); p['cut'] = p.get('cut') and max(1, round(p['cut'] * .75))
    nb = sum(p['beats'] for p in T['parts'])
    start = s0 + phase
    total = nb * period + .6

    srcs, credits = {}, {}
    for k, m in T['media'].items():
        try:
            if 'chunk' in m: path, meta = m['chunk'], m.get('meta', {})
            else: path, meta = media.get(m)
            srcs[k] = CClip(path) if path.lower().endswith(VIDEO) else CPhoto(path)
            if meta.get('license') or meta.get('pexels'): credits[meta.get('page') or meta.get('title')] = meta
        except BaseException as e: print('  media fail', k, str(e)[:80])
    if not srcs: raise SystemExit('no media')

    # timeline: shots + texts
    shots, texts, flashes, bw_spans = [], [], [], []
    b0 = 0
    for p in T['parts']:
        ks = [k for k in p['media'] if k in srcs] or list(srcs)
        cut = p.get('cut') or max(1, round(.85 / period))
        t_a, t_b = b0 * period, (b0 + p['beats']) * period
        i = 0
        while b0 + i * cut < b0 + p['beats']:
            s = (b0 + i * cut) * period; e = min(t_b, s + cut * period)
            shots.append((s, e - s, ks[i % len(ks)])); i += 1
        if p.get('bw'): bw_spans.append((t_a, t_b))
        if p.get('flash', True) and b0: flashes.append(t_a)
        for tx in p.get('texts', []):
            s = t_a + tx.get('at', 0) * period; e = t_a + tx['until'] * period if 'until' in tx else t_b
            texts.append(dict(tx, s=s, e=e, im=None if tx['kind'] == 'num' else text_block(tx['t'], tx['kind'])))
        b0 += p['beats']
    shots[-1] = (shots[-1][0], total - shots[-1][0], shots[-1][2])

    LUT = luts()
    yy, xx = np.mgrid[0:H, 0:W]; rr = np.sqrt(((xx - W / 2) / (W * .7)) ** 2 + ((yy - H / 2) / (H * .62)) ** 2)
    vig = Image.fromarray((np.clip(1.12 - rr * .5, .5, 1) * 255).astype(np.uint8)).convert('RGB')
    rng = np.random.default_rng(7); grain = []
    for _ in range(6):   # +/- noise as two images, applied with add/subtract
        g = np.repeat(np.repeat(rng.normal(0, 4.5, (H // 2, W // 2)), 2, 0), 2, 1)
        grain.append(tuple(Image.fromarray(np.clip(x, 0, 255).astype(np.uint8)).convert('RGB') for x in (g, -g)))
    white = Image.new('RGB', (W, H), WHITE)
    hfont = ImageFont.truetype(INTER_S, 28); ncache = {}

    mp4 = out / f'{slug}.mp4'
    fade_o = max(0, total - 1.4)
    enc = subprocess.Popen([FF, '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
                            '-ss', f'{start:.3f}', '-t', f'{total:.3f}', '-i', str(mp),
                            '-af', f'afade=t=in:d=0.25,afade=t=out:st={fade_o:.2f}:d=1.4,volume=0.92',
                            '-c:v', 'libx264', '-preset', 'fast', '-crf', '19', '-profile:v', 'high', '-pix_fmt', 'yuv420p',
                            '-c:a', 'aac', '-b:a', '192k', '-ar', str(SR), '-shortest', '-movflags', '+faststart', str(mp4)], stdin=subprocess.PIPE)
    si, st = -1, None
    try:
        for fi in range(int(total * FPS)):
            gt = fi / FPS
            while si + 1 < len(shots) and shots[si + 1][0] <= gt + 1e-6:
                si += 1; s0, d, k = shots[si]; st = srcs[k].shot(d)
            s0, d, k = shots[si]; t = gt - s0
            im = srcs[k].frame(st, t)
            bw = any(a_ <= gt < b_ for a_, b_ in bw_spans)
            if bw:   # old-photo look: sepia-ish mono, contrast, flicker
                fk = 1 - .03 * np.sin(gt * 37) ** 2
                L = im.convert('L')
                im = Image.merge('RGB', [L.point([int(max(0, min(255, ((v * m + o) - 128) * 1.12 + 128) * fk)) for v in range(256)])
                                        for m, o in ((1.04, 6), (.98, 2), (.88, -4))])
            else:
                im = ImageEnhance.Color(im.point(LUT)).enhance(1.12)
            im = ImageChops.multiply(im, vig)
            gp, gn = grain[fi % 6]; im = ImageChops.subtract(ImageChops.add(im, gp), gn)
            fl = 0
            for ft in flashes:
                if 0 <= gt - ft < .22: fl = .75 * (1 - (gt - ft) / .22) ** 2
            if fl > .01: im = Image.blend(im, white, fl)
            if t < .2 and si:
                z = 1 + .035 * (1 - t / .2) ** 2; cw, ch = W / z, H / z
                im = im.resize((W, H), Image.BILINEAR, box=((W - cw) / 2, (H - ch) / 2, (W + cw) / 2, (H + ch) / 2))
            # texts: fade + rise in, fade out
            for tx in texts:
                if not tx['s'] <= gt < tx['e']: continue
                q = gt - tx['s']; r_ = tx['e'] - gt
                al = min(1, q / .3, r_ / .25) if tx['kind'] != 'num' else min(1, q / .15, r_ / .2)
                if tx['kind'] == 'num':
                    p_ = min(1, q / 1.1); p_ = 1 - (1 - p_) ** 3
                    v = money(tx['v'] * p_, tx['v'])
                    if v not in ncache: ncache[v] = text_block(v, 'num')
                    ti = ncache[v]
                else: ti = tx['im']
                dy = int(24 * (1 - min(1, q / .4)) ** 2)
                if al < .99: ti = ti.copy(); ti.putalpha(ti.split()[3].point(lambda x_, al=al: int(x_ * al)))
                im.paste(ti, ((W - ti.width) // 2, Y[tx['kind']] - ti.height // 2 + dy), ti)
            d_ = ImageDraw.Draw(im); hw = d_.textlength(T['channel']['handle'], font=hfont)
            d_.text(((W - hw) / 2, 1800), T['channel']['handle'], font=hfont, fill=(225, 225, 225))
            enc.stdin.write(im.tobytes())
    except BaseException:
        enc.kill(); raise
    finally:
        for s_ in srcs.values():
            if isinstance(s_, CClip): s_.close()
    enc.stdin.close(); enc.wait()

    lines = [T['title'], '', T.get('description', '')]
    if T.get('sources'): lines += ['', 'Sources:'] + [f'- {s}' for s in T['sources']]
    lines += ['', mcredit, '', 'Footage:']
    for c in credits.values():
        if c.get('pexels'): lines.append(f"- Video by {c.get('artist') or 'unknown'} on Pexels: {c.get('page', '')}")
        else: lines.append(f"- {c['title']} — {c.get('artist') or ''} ({c['license']}) {c.get('page', '')}")
    (out / f'{slug}.txt').write_text('\n'.join(lines), encoding='utf-8')
    return mp4
