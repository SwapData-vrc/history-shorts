# 16:9 long-form renderer: history show episodes + long meme compilations
# spec json: {title, kind: show|memes, voice, rate, music_track, media{key:src}, segs[...], sources, description, thumb}
#   seg: {type: card, text, sub}  |  {type: line, text, media, kb, chapter}  |  {type: meme, text, media}
import json, re, subprocess
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from . import draw as D, media, voice, music
from .voice import FF, SR
from .render import track, mix, write_wav, align

W, H, FPS = 1920, 1080, 24
PAD = .25
BG = (16, 15, 14)

class KB:
    # ken burns over a still, any output size
    def __init__(s, path, kb, w, h):
        s.im = Image.open(path).convert('RGB'); s.kb = kb or [[.5, .5, 1], [.5, .5, 1.12]]; s.w, s.h = w, h
    def frame(s, t, dur):
        (x0, y0, z0), (x1, y1, z1) = s.kb
        p = t / max(dur, .01); p = p * p * (3 - 2 * p)
        cx, cy, z = x0 + (x1 - x0) * p, y0 + (y1 - y0) * p, z0 + (z1 - z0) * p
        iw, ih = s.im.size; r = s.w / s.h
        cw = min(iw, ih * r) / z; ch = cw / r
        l = max(0, min(cx * iw - cw / 2, iw - cw)); u = max(0, min(cy * ih - ch / 2, ih - ch))
        cw, ch = min(cw, iw - l), min(ch, ih - u)
        return s.im.resize((s.w, s.h), Image.BILINEAR, box=(l, u, l + cw, u + ch))

def grid_bg():
    im = Image.new('RGB', (W, H), BG); d = ImageDraw.Draw(im)
    for x in range(0, W, 80): d.line((x, 0, x, H), fill=(28, 26, 24), width=2)
    for y in range(0, H, 80): d.line((0, y, W, y), fill=(28, 26, 24), width=2)
    return im

def wrap(d, words, fnt, maxw):
    lines, cur = [], []
    for w in words:
        if cur and d.textlength(' '.join(cur + [w]), font=fnt) > maxw: lines.append(cur); cur = []
        cur.append(w)
    if cur: lines.append(cur)
    return lines

def shade(h):
    # bottom gradient for captions
    a = np.linspace(0, 1, h) ** 1.6 * 215
    g = np.repeat(a[:, None], W, 1).astype(np.uint8)
    return Image.fromarray(g, 'L')

def render_long(spec_path, out_dir='out'):
    T = json.loads(Path(spec_path).read_text(encoding='utf-8'))
    slug = Path(spec_path).stem; out = Path(out_dir); out.mkdir(exist_ok=True)
    vname, rate = T.get('voice', 'en-US-AndrewMultilingualNeural'), T.get('rate', '+5%')
    # narration
    segs, t0 = [], 0.0
    for sg in T['segs']:
        say = sg['text'] if sg['type'] != 'card' else (sg.get('say') or sg['text'])
        audio, wt = voice.say(re.sub(r'\[|\]|[yrg]:', '', say), vname, rate)
        dur = len(audio) / SR + PAD + (.6 if sg['type'] == 'card' else 0)
        segs.append(dict(s=sg, audio=audio, wt=wt, t0=t0, dur=dur, vdur=len(audio) / SR)); t0 += dur
    total = t0 + 1.0
    n = int(total * SR); vo = np.zeros(n, np.float32)
    for x in segs:
        a = int(x['t0'] * SR); vo[a:a + len(x['audio'])] += x['audio']
    mp, mcredit = music.pick(slug, T.get('music_track'))
    mus = track(mp, n) * (.22 if T.get('kind') == 'memes' else .14) if mp else np.zeros(n, np.float32)
    wav = out / f'{slug}.wav'; write_wav(wav, mix(vo, mus))

    grid = grid_bg(); sh = shade(420)
    fcap = D.font(D.FS, 54); fmeme = D.font(D.FB, 76); fcard = D.font(D.FB, 110); fsub = D.font(D.FS, 44)
    fchap = D.font(D.FS, 34)
    credits, cache = {}, {}
    mp4 = out / f'{slug}.mp4'
    enc = subprocess.Popen([FF, '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
                            '-r', str(FPS), '-i', '-', '-i', str(wav), '-c:v', 'libx264', '-preset', 'veryfast',
                            '-crf', '23', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '160k', '-shortest',
                            '-movflags', '+faststart', str(mp4)], stdin=subprocess.PIPE)
    fi = 0; fr = grid
    try:
        for x in segs:
            sg = x['s']; kind = sg['type']
            src = None
            if kind != 'card':
                k = sg['media']
                if k not in cache:
                    path, meta = media.get(T['media'][k]); cache[k] = path
                    if meta.get('license'): credits[meta['title']] = meta
                if kind == 'line': src = KB(cache[k], sg.get('kb'), W, H)
                else:   # meme: fit image in box under caption
                    im = Image.open(cache[k]).convert('RGB'); bw, bh = 1500, 760
                    sc = min(bw / im.width, bh / im.height); im = im.resize((int(im.width * sc), int(im.height * sc)), Image.LANCZOS)
                    src = KB.__new__(KB); src.im = im; src.kb = [[.5, .5, 1], [.5, .5, 1.06]]; src.w, src.h = im.size
            words = sg['text'].split()
            d0 = ImageDraw.Draw(grid)
            if kind == 'line': lines = wrap(d0, words, fcap, 1600)
            elif kind == 'meme': lines = wrap(d0, words, fmeme, 1700)
            else: lines = wrap(d0, words, fcard, 1600)
            flat = [w for ln in lines for w in ln]
            rev = align(flat, x['wt']) if kind != 'card' else [0] * len(flat)
            ends = rev[1:] + [x['vdur']]
            nfr = int(round((x['t0'] + x['dur']) * FPS)) - fi
            for f in range(nfr):
                t = f / FPS; gt = x['t0'] + t
                if kind == 'card':
                    fr = grid.copy(); d = ImageDraw.Draw(fr)
                    p = min(1, t / .35)
                    if sg.get('sub'):
                        tw = d.textlength(sg['sub'], font=fsub); d.text(((W - tw) / 2, 330), sg['sub'], font=fsub, fill=D.COL['y'])
                    y = 420 - (1 - p) * 30
                    for ln in lines:
                        s = ' '.join(ln); tw = d.textlength(s, font=fcard)
                        d.text(((W - tw) / 2, y), s, font=fcard, fill=D.lerp(BG, (255, 255, 255), p)); y += 130
                elif kind == 'line':
                    fr = src.frame(t, x['dur'])
                    if f < 6: fr = Image.blend(fr, Image.new('RGB', fr.size, (255, 255, 255)), (.25, .15, .08, .04, .02, 0)[f])
                    fr.paste((0, 0, 0), (0, H - 420, W, H), sh); d = ImageDraw.Draw(fr)
                    if sg.get('chapter'):
                        d.rounded_rectangle((40, 36, 60 + d.textlength(sg['chapter'], font=fchap), 92), 12, fill=(0, 0, 0))
                        d.text((50, 44), sg['chapter'], font=fchap, fill=D.COL['y'])
                    y = H - 70 - len(lines) * 72; i = 0
                    for ln in lines:
                        lw = d.textlength(' '.join(ln), font=fcap); xx = (W - lw) / 2
                        for w in ln:
                            ww = d.textlength(w, font=fcap)
                            on = rev[i] <= t < max(ends[i], rev[i] + .15) and t < x['vdur']
                            if on:
                                bb = d.textbbox((xx, y), w, font=fcap)
                                d.rounded_rectangle((bb[0] - 8, bb[1] - 6, bb[2] + 8, bb[3] + 8), 10, fill=D.COL['y'])
                                d.text((xx, y), w, font=fcap, fill=(0, 0, 0))
                            else:
                                d.text((xx, y), w, font=fcap, fill=(255, 255, 255) if t >= rev[i] else (150, 150, 150),
                                       stroke_width=2, stroke_fill=(0, 0, 0))
                            xx += ww + d.textlength(' ', font=fcap); i += 1
                        y += 72
                else:   # meme
                    fr = grid.copy(); im = src.frame(t, x['dur'])
                    fr.paste(im, ((W - im.width) // 2, H - 40 - im.height)); d = ImageDraw.Draw(fr)
                    y = 40 + max(0, 3 - len(lines)) * 45
                    for ln in lines:
                        s = ' '.join(ln); tw = d.textlength(s, font=fmeme)
                        d.text(((W - tw) / 2, y), s, font=fmeme, fill=(255, 255, 255), stroke_width=5, stroke_fill=(0, 0, 0)); y += 92
                ImageDraw.Draw(fr).rectangle((0, H - 6, int(W * gt / total), H), fill=D.COL['y'])
                enc.stdin.write(fr.tobytes()); fi += 1
        for _ in range(int(total * FPS) - fi): enc.stdin.write(fr.tobytes())
    except BaseException:
        enc.kill(); raise
    enc.stdin.close(); enc.wait(); wav.unlink()

    # thumbnail 1280x720: first photo + big text
    try:
        k0 = next(sg['media'] for sg in T['segs'] if sg['type'] != 'card')
        th = KB(cache[k0], [[.5, .45, 1.15], [.5, .45, 1.15]], 1280, 720).frame(0, 1)
        th = Image.blend(th, Image.new('RGB', th.size), .25); d = ImageDraw.Draw(th)
        txt = (T.get('thumb') or T['title']).upper()
        for fs in (150, 130, 110, 96, 84):
            ft = D.font(D.FB, fs); ls = wrap(d, txt.split(), ft, 1180)
            if len(ls) <= 2: break
        y = 720 - 50 - len(ls) * int(fs * 1.1)
        for ln in ls:
            s = ' '.join(ln); d.text((50, y), s, font=ft, fill=D.COL['y'], stroke_width=8, stroke_fill=(0, 0, 0)); y += int(fs * 1.1)
        th.save(out / f'{slug}.thumb.jpg', quality=90)
    except Exception as e: print('  thumb fail', e)

    lines = [T['title'], '', T.get('description', ''), '', 'Sources:'] + [f'- {s}' for s in T.get('sources', [])]
    if mcredit: lines += ['', mcredit]
    lines += ['', 'Images:'] + [f"- {c['title']} — {c.get('artist') or ''} ({c['license']}) {c.get('page', '')}" for c in credits.values()]
    (out / f'{slug}.txt').write_text('\n'.join(lines), encoding='utf-8')
    return mp4
