# full-bleed 9:16 renderer
#   edit    sports edit: cuts on the music beat, speed ramps on clips, shake/zoom/flash/rgb split, name tag, glow captions
#   memes   meme cards: whole image on blurred fill, white caption card on top
#   explain why-video: big caps words up top, count-up number cards, mystery bed
import json, re, subprocess
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from . import draw as D, media, voice, music
from .render import track, mix, write_wav, align
from .voice import FF, SR

W, H, FPS = 1080, 1920, 30
BY, BH = 300, 1320                      # landscape media band; portrait media fills frame
ANTON = str(D.FONTS / 'Anton-Regular.ttf')
YEL, CYAN, PINK, WHITE, BLUE = (255, 222, 60), (80, 220, 255), (255, 84, 160), (255, 255, 255), (38, 120, 255)
HI = {'y': YEL, 'g': CYAN, 'r': PINK, 'w': WHITE}
VIDEO = ('.mp4', '.webm', '.ogv', '.mov')

def F(size, anton=False): return ImageFont.truetype(ANTON if anton else D.font_path(D.FB), size)

def vdur(p):
    out = subprocess.run([FF, '-i', p], capture_output=True, text=True).stderr
    m = re.search(r'Duration: (\d+):(\d+):([\d.]+)', out)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0

def blur_fill(im):
    # any PIL img -> full-frame dark blurred fill. tiny-res blur = cheap
    sm = im.resize((54, 96), Image.BILINEAR).filter(ImageFilter.GaussianBlur(3))
    return np.asarray(sm.resize((W, H), Image.BILINEAR), np.float32) * .5

def kb_crop(im, kb, p, tw, th):
    (x0, y0, z0), (x1, y1, z1) = kb
    p = p * p * (3 - 2 * p)
    cx, cy, z = x0 + (x1 - x0) * p, y0 + (y1 - y0) * p, z0 + (z1 - z0) * p
    iw, ih = im.size; r = tw / th
    cw = min(iw, ih * r) / z; ch = cw / r
    l = max(0, min(cx * iw - cw / 2, iw - cw)); u = max(0, min(cy * ih - ch / 2, ih - ch))
    return np.asarray(im.resize((tw, th), Image.BICUBIC, box=(l, u, l + min(cw, iw - l), u + min(ch, ih - u))), np.float32)

# ---------- sources: .shot(d) -> per-shot state; .frame(state, t) -> (H,W,3) float32
class Photo:
    def __init__(s, path, fit=False, wide=False):
        s.im = Image.open(path).convert('RGB'); s.fit = fit
        if s.im.height > 2400: s.im = s.im.resize((int(s.im.width * 2400 / s.im.height), 2400), Image.LANCZOS)
        iw, ih = s.im.size; s.portrait = ih >= iw * 1.25 or ih >= 1300   # tall or sharp enough -> fill whole frame
        s.bg = blur_fill(s.im)
        if fit:   # whole image, no crop (memes)
            if wide:   # full width under the bar, crop if very tall
                w, h = W, 1240; sc = max(W / iw, h / ih); cw_, ch_ = W / sc, h / sc   # cover: fill the whole area
                l, u = (iw - cw_) / 2, (ih - ch_) * .35                                # bias up, faces sit high
                im2 = s.im.resize((w, h), Image.LANCZOS, box=(l, u, l + cw_, u + ch_)); y = 560
            else:
                sc = min(W * .92 / iw, 1060 / ih); w, h = int(iw * sc), int(ih * sc); y = 560 + (1060 - h) // 2
                im2 = s.im.resize((w, h), Image.LANCZOS)
            fr = s.bg.copy(); x = (W - w) // 2
            fr[y:y + h, x:x + w] = np.asarray(im2, np.float32)
            s.full = fr
        s.n = 0
    def shot(s, d):
        kbs = [[[.5, .5, 1], [.5, .45, 1.18]], [[.35, .5, 1.15], [.65, .5, 1.15]], [[.5, .5, 1.3], [.5, .5, 1.05]],
               [[.65, .45, 1.1], [.35, .5, 1.25]]]
        s.n += 1; return dict(kb=kbs[s.n % 4], d=d)
    def frame(s, st, t):
        if s.fit:
            z = 1 + .05 * t / max(st['d'], .1); cw, ch = W / z, H / z
            return np.asarray(Image.fromarray(s.full.astype(np.uint8)).resize((W, H), Image.BILINEAR,
                              box=((W - cw) / 2, (H - ch) / 2, (W + cw) / 2, (H + ch) / 2)), np.float32)
        p = t / max(st['d'], .1)
        if s.portrait: return kb_crop(s.im, st['kb'], p, W, H)
        fr = s.bg.copy(); fr[BY:BY + BH] = kb_crop(s.im, st['kb'], p, W, BH); return fr

def ramp(d, ramped):
    # output frame -> source seconds. fast -> hard slow-mo mid shot -> fast
    n = max(1, int(round(d * FPS))); u = np.arange(n) / n
    sp = 1.0 + 0 * u if not ramped else 1.35 - .98 * np.exp(-((u - .5) / .17) ** 2)
    return np.concatenate([[0], np.cumsum(sp)[:-1]]) / FPS, sp

class Clip:
    def __init__(s, path):
        s.path = path; s.L = vdur(path); s.next = s.L * .08; s.p = None
    def shot(s, d, ramped=True):
        if s.p: s.p.kill()
        st_t, sp = ramp(d, ramped)
        need = st_t[-1] + .6
        if s.next + need > s.L * .95: s.next = s.L * .05
        start = s.next; s.next += need + .5
        vf = f'scale={W}:{BH}:force_original_aspect_ratio=increase,crop={W}:{BH},fps={FPS}'
        s.p = subprocess.Popen([FF, '-loglevel', 'error', '-ss', f'{start:.2f}', '-i', s.path, '-t', f'{need + .5:.2f}', '-an',
                                '-vf', vf, '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE)
        s.fa = s.fb = None; s.L_i = -1
        s._read(); s._read()
        return dict(st=st_t, sp=sp, d=d)
    def _read(s):
        b = s.p.stdout.read(W * BH * 3)
        if len(b) == W * BH * 3:
            s.fa, s.fb = s.fb, np.frombuffer(b, np.uint8).reshape(BH, W, 3).astype(np.float32); s.L_i += 1
            if s.fa is None: s.fa = s.fb
            return True
        return False
    def frame(s, st, t):
        k = min(int(t * FPS), len(st['st']) - 1); f = st['st'][k] * FPS; i = int(f)
        while s.L_i < i + 1 and s._read(): pass
        fr_ = f - i
        a = s.fa if s.L_i == i + 1 else s.fb
        band = a * (1 - fr_) + s.fb * fr_ if s.L_i == i + 1 and fr_ > .08 else a
        full = blur_fill(Image.fromarray(band.astype(np.uint8))); full[BY:BY + BH] = band
        return full
    def close(s):
        if s.p: s.p.kill()

# ---------- text
def text_img(words, size, anton=False, maxw=960, stroke=8, glow=True, caps=False, lh=1.12):
    # [(word, color)] -> RGBA, centered lines, black stroke, colored glow, soft drop shadow
    f = F(size, anton); d0 = ImageDraw.Draw(Image.new('L', (1, 1)))
    words = [((w.upper() if caps else w), c) for w, c in words]
    sp = d0.textlength(' ', font=f); lines, cur, cw = [], [], 0
    for w, c in words:
        tw = d0.textlength(w, font=f)
        if cur and cw + sp + tw > maxw: lines.append((cur, cw)); cur, cw = [], 0
        cw += (sp if cur else 0) + tw; cur.append((w, c, tw))
    if cur: lines.append((cur, cw))
    pad = 40; LH = int(size * lh); bw = int(max(l for _, l in lines)) + 2 * pad; bh = LH * len(lines) + 2 * pad
    txt = Image.new('RGBA', (bw, bh)); gl = Image.new('RGBA', (bw, bh)); sh = Image.new('RGBA', (bw, bh))
    dt, dg, ds = ImageDraw.Draw(txt), ImageDraw.Draw(gl), ImageDraw.Draw(sh)
    for li, (ln, lw) in enumerate(lines):
        x = (bw - lw) / 2; y = pad + li * LH
        for w, c, tw in ln:
            col = HI.get(c, WHITE)
            ds.text((x, y + size * .08), w, font=f, fill=(0, 0, 0, 200), stroke_width=stroke, stroke_fill=(0, 0, 0, 200))
            if glow and col != WHITE: dg.text((x, y), w, font=f, fill=col + (255,), stroke_width=stroke + 4, stroke_fill=col + (255,))
            dt.text((x, y), w, font=f, fill=col + (255,), stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
            x += tw + sp
    out = sh.filter(ImageFilter.GaussianBlur(8))
    if glow: out = Image.alpha_composite(out, gl.filter(ImageFilter.GaussianBlur(16)))
    return Image.alpha_composite(out, txt)

def card_img(text, size=62, maxw=900, center=False):
    # white rounded meme caption card, black text
    f = F(size); d0 = ImageDraw.Draw(Image.new('L', (1, 1)))
    lines, cur = [], ''
    for w in text.split():
        t = (cur + ' ' + w).strip()
        if cur and d0.textlength(t, font=f) > maxw: lines.append(cur); cur = w
        else: cur = t
    lines.append(cur)
    LH = int(size * 1.25); bw = maxw + 80; bh = LH * len(lines) + 70
    im = Image.new('RGBA', (bw, bh)); d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, bw - 1, bh - 1), 34, fill=(255, 255, 255, 250))
    for i, ln in enumerate(lines):
        x = (bw - d.textlength(ln, font=f)) / 2 if center else 40
        d.text((x, 35 + i * LH), ln, font=f, fill=(15, 15, 15))
    return im

def pill(text, size=50, fill=BLUE):
    f = F(size); d0 = ImageDraw.Draw(Image.new('L', (1, 1))); tw = d0.textlength(text, font=f)
    im = Image.new('RGBA', (int(tw) + 70, int(size * 1.6))); d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, im.width - 1, im.height - 1), im.height // 2, fill=fill + (255,), outline=WHITE + (255,), width=5)
    d.text((35, size * .22), text, font=f, fill=WHITE); return im

SMALL = {'a', 'an', 'the', 'of', 'to', 'in', 'on', 'and', 'or', 'for', 'at', 'by', 'with', 'from', 'his', 'her', 'its', 'their', 'was', 'is'}
def chunks(lay, rev, maxw, maxc):
    # group display words -> caption chunks [(i0, i1)]
    out, i = [], 0
    while i < len(lay):
        j = i + 1
        while j < len(lay) and j - i < maxw and len(' '.join(w for w, _ in lay[i:j + 1])) <= maxc \
                and not re.search(r'[.,;:?!]$', lay[j - 1][0]): j += 1
        while j < len(lay) and j - i <= maxw and lay[j - 1][0].lower() in SMALL                 and len(' '.join(w for w, _ in lay[i:j + 1])) <= maxc + 6: j += 1   # pull next word after a small one
        out.append((i, j)); i = j
    if len(out) >= 2 and out[-1][1] - out[-1][0] == 1:   # lone last word -> join the chunk before it
        (a, b), (c, d) = out[-2], out[-1]
        if not re.search(r'[.,;:?!]$', lay[b - 1][0]) and len(' '.join(w for w, _ in lay[a:d])) <= maxc + 6: out[-2:] = [(a, d)]
    return out

EMOJI = Path(__file__).resolve().parent.parent / 'cache' / 'emoji'
def emoji_img(code, size):
    # noto emoji png (apache 2.0), cached
    import requests
    EMOJI.mkdir(parents=True, exist_ok=True); f = EMOJI / f'{code}.png'
    if not f.exists():
        r = requests.get(f'https://raw.githubusercontent.com/googlefonts/noto-emoji/main/3D/png/512/emoji_u{code}.png',
                         headers=media.UA, timeout=30)
        r.raise_for_status(); f.write_bytes(r.content)
    return Image.open(f).convert('RGBA').resize((size, size), Image.LANCZOS)

def bars_img(bars, p):
    # 2-3 horizontal bars growing in, value labels. bars [[value_str, label]]
    mult = lambda v: 1e9 if 'billion' in v else 1e6 if 'million' in v else 1e3 if 'thousand' in v else 1
    vals = [float(re.sub(r'[^\d.]', '', v) or 0) * mult(v) for v, _ in bars]; top = max(vals) or 1
    im = Image.new('RGBA', (940, 150 * len(bars) + 40)); d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, im.width - 1, im.height - 1), 36, fill=(255, 255, 255, 238))
    fl, fv = F(40), F(64, True); cols = [BLUE, PINK, (40, 190, 110)]
    for i, ((v, lab), x) in enumerate(zip(bars, vals)):
        q = max(0, min(1, p * 1.6 - i * .3)); q = 1 - (1 - q) ** 3
        y = 30 + i * 150
        d.text((40, y), lab[:26].upper(), font=fl, fill=(30, 30, 30))
        w = int(40 + 640 * x / top * q)
        d.rounded_rectangle((40, y + 52, 40 + w, y + 122), 18, fill=cols[i % 3])
        d.text((60 + w, y + 46), v, font=fv, fill=(20, 20, 20))
    return im

def pops(n, at, amp=.4):
    out = np.zeros(n, np.float32); L = int(.12 * SR); tt = np.arange(L) / SR
    snd = (np.sin(2 * np.pi * (900 - 2500 * tt) * tt) * np.exp(-tt * 40) * amp).astype(np.float32)
    for b in at:
        a = int(b * SR)
        if 0 <= a < n - L: out[a:a + L] += snd
    return out

def whip(old, new, u, vert=False):
    # slide old out / new in, smeared along the motion
    u = u * u * (3 - 2 * u); c = Image.new('RGB', (W, H))
    if vert: c.paste(old, (0, int(-H * u))); c.paste(new, (0, int(H * (1 - u))))
    else: c.paste(old, (int(-W * u), 0)); c.paste(new, (int(W * (1 - u)), 0))
    sm = c.resize((W, H // 14) if vert else (W // 14, H), Image.BILINEAR).resize((W, H), Image.BILINEAR)
    return Image.blend(c, sm, .65 * np.sin(np.pi * u))

def glitch(im, k, seed):
    a = np.asarray(im).copy(); rng = np.random.default_rng(seed)
    for _ in range(7):
        y = rng.integers(0, H - 120); h = rng.integers(30, 160); dx = int(rng.integers(-80, 80) * k)
        a[y:y + h] = np.roll(a[y:y + h], dx, axis=1)
    kx = max(1, int(18 * k)); a[:, kx:, 0] = a[:, :-kx, 0]; a[:, :-kx, 2] = a[:, kx:, 2]
    return Image.fromarray(a)

# ---------- audio
def whoosh(n, at, amp=.55):
    out = np.zeros(n, np.float32); rng = np.random.default_rng(3)
    for b in at:
        a = int((b - .22) * SR); L = int(.45 * SR)
        if a < 0 or a + L > n: continue
        x = np.convolve(rng.standard_normal(L), np.ones(24) / 24, 'same')
        out[a:a + L] += (x * np.sin(np.linspace(0, np.pi, L)) ** 2 * amp).astype(np.float32)
    return out

def hits(n, at, amp=.5):
    # low thump for strong edit hits
    out = np.zeros(n, np.float32); L = int(.3 * SR); tt = np.arange(L) / SR
    th = (np.sin(2 * np.pi * (55 + 60 * np.exp(-tt * 30)) * tt) * np.exp(-tt * 12) * amp).astype(np.float32)
    for b in at:
        a = int(b * SR)
        if 0 <= a < n - L: out[a:a + L] += th
    return out

# ---------- main
def render(topic_path, out_dir='out'):
    T = json.loads(Path(topic_path).read_text(encoding='utf-8'))
    slug = Path(topic_path).stem; out = Path(out_dir); out.mkdir(exist_ok=True)
    style = T.get('style', 'explain'); edit, quick = style == 'edit', style == 'quick'; memes = style in ('memes', 'quick')
    vname, rate = T.get('voice', 'en-US-AndrewMultilingualNeural'), T.get('rate', '+0%')

    beats, t0 = [], 0.0
    for b in T['beats']:
        words = D.parse(b['text'])
        if b.get('hold'): audio, wt = np.zeros(int(b['hold'] * SR), np.float32), []   # silent beat
        else: audio, wt = voice.say(b.get('say') or ' '.join(w for w, _ in words), vname, rate)
        dur = len(audio) / SR + (0 if b.get('hold') else .35 if memes else .12)
        beats.append(dict(b=b, words=words, audio=audio, wt=wt, t0=t0, dur=dur, vdur=len(audio) / SR))
        t0 += dur
    total = t0 + .5
    n = int(total * SR); vo = np.zeros(n, np.float32)
    for x in beats: a = int(x['t0'] * SR); vo[a:a + len(x['audio'])] += x['audio']

    mp, mcredit = music.pick(slug, T.get('music_track'))
    mus = track(mp, n) * (.5 if edit else .62 if quick else .36) if mp else np.zeros(n, np.float32)
    grid = None
    if edit and mp:
        try: grid = np.array(music.beat_grid(mp, total))
        except Exception as e: print('  beat grid fail', e)
    if grid is None or len(grid) < 4: grid = np.arange(0, total + 1, .5)

    # media
    credits, srcs = {}, {}
    for k, m in T['media'].items():
        try:
            path, meta = media.get(m)
            srcs[k] = Clip(path) if path.lower().endswith(VIDEO) else Photo(path, fit=memes, wide=quick)
            if meta.get('license'): credits[meta['title']] = meta
        except BaseException as e: print('  media fail', k, str(e)[:80])
    if not srcs: raise SystemExit('no media')
    keys = list(srcs)

    # shots: (t_start, dur, key)
    shots = []
    if edit:   # on the music: clips 4 beats (ramp), photos 2 beats
        i, ki = 0, 0
        while i < len(grid) - 1 and grid[i] < total:
            k = keys[ki % len(keys)]; ki += 1
            step = 4 if isinstance(srcs[k], Clip) else 2
            j = min(i + step, len(grid) - 1); a = grid[i] if i else 0
            shots.append((a, grid[j] - a, k)); i = j
    else:      # per narration line; explain splits long lines into ~2.2s shots
        ki = 0
        for x in beats:
            k0 = x['b']['media'] if x['b']['media'] in srcs else keys[0]
            parts = 1 if memes else max(1, round(x['dur'] / 2.2))
            for p in range(parts):
                k = k0 if p == 0 else keys[(keys.index(k0) + p) % len(keys)]
                shots.append((x['t0'] + x['dur'] * p / parts, x['dur'] / parts, k))
        shots[-1] = (shots[-1][0], total - shots[-1][0], shots[-1][2])
    cut_t = [s[0] for s in shots]
    sfx = whoosh(n, [b['t0'] for b in beats[1:]] if not edit else [], .5)
    if edit: sfx += hits(n, list(grid[4::8]), .55)
    if quick: sfx += hits(n, [x['t0'] for x in beats if x['b'].get('punch')], .8)
    et = lambda x: x['t0'] + (.04 if x['b'].get('hold') else min(.5, x['vdur'] * .5))
    emo_t = [et(x) for x in beats if x['b'].get('emoji')]
    sfx += pops(n, emo_t)
    wav = out / f'{slug}.wav'; write_wav(wav, mix(vo, mus + sfx))

    # captions per beat
    caps = []   # (t_start, t_end, RGBA, y_center)
    for x in beats:
        b = x['b']
        if b.get('stamp'): caps.append((x['t0'], x['t0'] + x['dur'], pill(b['stamp'], 40, (30, 160, 90)), 610, 'card'))
        if b.get('ptext'):
            pt = b['ptext']; head, _, tail = pt.partition(':') if ':' in pt else ('', '', pt)
            ws = [(w, 'w') for w in (head + ':').split()] if head else []
            ws += [(w, 'y') for w in tail.split()]
            caps.append((x['t0'], x['t0'] + x['dur'], text_img(ws, 128, anton=True, caps=True, stroke=11, maxw=1000), 1450, 'pop'))
        if memes and b.get('top'):
            caps.append((x['t0'], x['t0'] + x['dur'], card_img(b['top'], 70, 960, True) if quick else card_img(b['top']), 330, 'card')); continue
        lay = x['words']; rev = align([w for w, _ in lay], x['wt'])
        mw, mc = (2, 14) if style == 'explain' else (3, 18)
        ch = chunks(lay, rev, mw, mc)
        for ci, (i0, i1) in enumerate(ch):
            a = x['t0'] + (0 if ci == 0 else rev[i0])
            e = x['t0'] + (rev[ch[ci + 1][0]] if ci + 1 < len(ch) else x['dur'])
            if style == 'explain': im = text_img(lay[i0:i1], 118, anton=True, caps=True, stroke=9); y = 270
            else: im = text_img(lay[i0:i1], 88, stroke=7); y = 1240 if edit else 1640
            caps.append((a, e, im, y, 'pop'))
    nums = []   # explain: count-up number cards
    for x in beats:
        nm = x['b'].get('num')
        if nm: nums.append((x['t0'], x['t0'] + x['dur'], nm))
    bars = [(x['t0'], x['t0'] + x['dur'], x['b']['bars']) for x in beats if x['b'].get('bars')]
    emos = []
    for x in beats:
        if x['b'].get('emoji'):
            try: emos.append((et(x), x['t0'] + x['dur'], emoji_img(x['b']['emoji'], 230)))
            except Exception as e: print('  emoji fail', str(e)[:60])
    tag = text_img([(T['tag'], 'w')], 72, stroke=6, glow=False) if T.get('tag') else None
    hfont = F(30)

    vig = None
    if not memes:
        yy, xx = np.mgrid[0:H, 0:W]; r = np.sqrt(((xx - W / 2) / (W * .75)) ** 2 + ((yy - H / 2) / (H * .7)) ** 2)
        vig = np.clip(1.15 - r * .55, .55, 1)[..., None].astype(np.float32)
    lut = np.clip((np.arange(256) - 128) * (1.16 if edit else 1.06) + 128 + (4 if edit else 0), 0, 255).astype(np.float32)

    mp4 = out / f'{slug}.mp4'
    enc = subprocess.Popen([FF, '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS),
                            '-i', '-', '-i', str(wav), '-c:v', 'libx264', '-preset', 'fast', '-crf', '17', '-profile:v', 'high', '-pix_fmt', 'yuv420p',
                            '-c:a', 'aac', '-b:a', '192k', '-shortest', '-movflags', '+faststart', str(mp4)], stdin=subprocess.PIPE)
    nfr = int(total * FPS); si = -1; st = None; prev = None; ncache = {}; last = None; cut_from = None
    TR = ['whip', 'zoom', 'glitch', 'whipv'] if not edit else ['zoom', 'zoom', 'glitch', 'whip']
    try:
        for fi in range(nfr):
            gt = fi / FPS
            while si + 1 < len(shots) and shots[si + 1][0] <= gt + 1e-6:
                si += 1; cut_from = last; s0, d, k = shots[si]; st = srcs[k].shot(d) if not isinstance(srcs[k], Clip) else srcs[k].shot(d, edit)
            s0, d, k = shots[si]; t = gt - s0; src = srcs[k]
            fr = src.frame(st, t)
            dc = t
            nb = int(np.searchsorted(grid, gt, 'right')); db = gt - grid[nb - 1] if nb else 9
            strong = edit and nb % 4 == 1 and db < .15
            # grade
            if not memes:
                fr = lut[fr.astype(np.uint8)]
                g = fr.mean(2, keepdims=True); fr = g + (fr - g) * (1.28 if edit else 1.1)
                if edit: fr[..., 2] += (1 - g[..., 0] / 255) * 14; fr[..., 0] += (g[..., 0] / 255) * 8   # teal lows, warm highs
                fr *= vig
            if edit and isinstance(src, Clip) and prev is not None and st['sp'][min(int(t * FPS), len(st['sp']) - 1)] > 1.2:
                fr = fr * .68 + prev * .32   # motion blur on fast parts
            prev = fr
            # zoom punch + shake
            z = 1 + .11 * max(0, 1 - dc / .25) ** 2 + (.05 * max(0, 1 - db / .18) ** 2 if edit else 0)
            sx = sy = 0
            if edit and db < .16: sx, sy = 12 * np.sin(gt * 97) * (1 - db / .16), 9 * np.cos(gt * 83) * (1 - db / .16)
            fr = np.clip(fr, 0, 255).astype(np.uint8)
            if strong:   # rgb split
                kx = int(16 * (1 - db / .15))
                if kx: fr = fr.copy(); fr[:, kx:, 0] = fr[:, :-kx, 0]; fr[:, :-kx, 2] = fr[:, kx:, 2]
            im = Image.fromarray(fr)
            if z > 1.002 or sx or sy:
                cw, chh = W / z, H / z; cx, cy = W / 2 + sx, H / 2 + sy
                if z < 1.02: cw, chh = W / 1.02, H / 1.02   # room for shake
                im = im.resize((W, H), Image.BILINEAR, box=(cx - cw / 2, cy - chh / 2, cx + cw / 2, cy + chh / 2))
            tr = TR[si % len(TR)] if si and cut_from is not None and not memes else 'zoom'
            if tr in ('whip', 'whipv') and t < .2: im = whip(cut_from, im, t / .2, tr == 'whipv')
            if tr == 'glitch' and t < .17: im = glitch(im, 1 - t / .17, fi)
            fl = (.55 * max(0, 1 - db / .1) if strong else 0) + (.35 * max(0, 1 - dc / .1) if si and tr == 'zoom' and not edit else 0)
            if fl > .01: im = Image.blend(im, Image.new('RGB', im.size, WHITE), min(fl, .6))
            last = im.copy()
            # number card
            for a, e, nm in nums:
                if a <= gt < e:
                    p = min(1, (gt - a) / .7); v = nm['v']
                    digits = re.sub(r'\D', '', v)
                    if digits and not re.fullmatch(r'1[0-9]{3}|20[0-9]{2}', v) and int(digits) > 20:
                        cur = int(int(digits) * (1 - (1 - p) ** 3)); v = re.sub(r'[\d,]+', f'{cur:,}', v, 1)
                    if v not in ncache: ncache[v] = text_img([(v, 'y')], 230, anton=True, stroke=12, glow=False)
                    ni = ncache[v]
                    sc = 1 + .25 * max(0, 1 - (gt - a) / .15)
                    if sc > 1: ni = ni.resize((int(ni.width * sc), int(ni.height * sc)), Image.BILINEAR)
                    im.paste(ni, ((W - ni.width) // 2, 900 - ni.height // 2), ni)
                    if nm.get('label'):
                        pl = pill(nm['label'][:28]); im.paste(pl, ((W - pl.width) // 2, 1080), pl)
            for a, e, bs in bars:
                if a <= gt < e:
                    bi_ = bars_img(bs, (gt - a) / .9); im.paste(bi_, ((W - bi_.width) // 2, 760), bi_)
            for a, e, ei in emos:
                if a <= gt < e:
                    q = (gt - a) / .18; sc = 1.35 - .35 * min(1, q) if q < 1.6 else 1 + .04 * np.sin((gt - a) * 9)
                    if q < 1: sc = .3 + 1.05 * q
                    e2 = ei.resize((int(230 * sc), int(230 * sc)), Image.BILINEAR).rotate(8 * np.sin((gt - a) * 6), Image.BILINEAR)
                    ex, ey = (W * .8, 760) if quick else (W * .74, 1450)
                    im.paste(e2, (int(ex - e2.width / 2), int(ey - e2.height / 2)), e2)
            # captions
            for a, e, ci, y, kind in caps:
                if a <= gt < e:
                    if kind == 'pop' and gt - a < .1:
                        sc = 1.18 - 1.8 * (gt - a); ci = ci.resize((int(ci.width * sc), int(ci.height * sc)), Image.BILINEAR)
                    im.paste(ci, ((W - ci.width) // 2, int(y - ci.height / 2)), ci)
            if tag: im.paste(tag, (20, 120), tag)
            d_ = ImageDraw.Draw(im)
            hw = d_.textlength(T['channel']['handle'], font=hfont)
            d_.text(((W - hw) / 2, 1790), T['channel']['handle'], font=hfont, fill=(235, 235, 235), stroke_width=2, stroke_fill=(0, 0, 0))
            enc.stdin.write(im.tobytes())
    except BaseException:
        enc.kill(); raise
    finally:
        for s_ in srcs.values():
            if isinstance(s_, Clip): s_.close()
    enc.stdin.close(); enc.wait(); wav.unlink()

    lines = [T['title'], '', T.get('description', ''), '', 'Sources:'] + [f'- {s}' for s in T.get('sources', [])]
    if mcredit: lines += ['', mcredit]
    lines += ['', 'Footage:'] + [f"- {c['title']} — {c.get('artist') or ''} ({c['license']}) {c.get('page', '')}" for c in credits.values()]
    (out / f'{slug}.txt').write_text('\n'.join(lines), encoding='utf-8')
    return mp4
