# topic json -> mp4
import json, re, subprocess, wave
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageEnhance
from . import draw as D, media, voice, music
from .voice import FF, SR

FPS = 30
PAD = 0.1                          # silence after each beat
MW, MH = D.WIN[2], D.WIN[3]

# ---------- media sources -> np frames (MH,MW,3)
class Still:
    def __init__(s, path, kb):
        s.im = Image.open(path).convert('RGB'); s.kb = kb or [[.5, .5, 1], [.5, .5, 1.12]]
    def frame(s, t, dur):
        (x0, y0, z0), (x1, y1, z1) = s.kb
        p = t / max(dur, .01); p = p * p * (3 - 2 * p)
        cx, cy, z = x0 + (x1 - x0) * p, y0 + (y1 - y0) * p, z0 + (z1 - z0) * p
        iw, ih = s.im.size; r = MW / MH
        cw = min(iw, ih * r) / z; ch = cw / r
        l = max(0, min(cx * iw - cw / 2, iw - cw)); u = max(0, min(cy * ih - ch / 2, ih - ch))
        cw, ch = min(cw, iw - l), min(ch, ih - u)   # float rounding guard
        return np.asarray(s.im.resize((MW, MH), Image.BILINEAR, box=(l, u, l + cw, u + ch)))

class Clip:
    def __init__(s, path, start, dur, crop):
        vf = []
        if crop: vf.append('crop=%d:%d:%d:%d' % (crop[2], crop[3], crop[0], crop[1]))
        vf += [f'scale={MW}:{MH}:force_original_aspect_ratio=increase', f'crop={MW}:{MH}', f'fps={FPS}']
        s.p = subprocess.Popen([FF, '-loglevel', 'error', '-ss', str(start), '-i', path, '-t', str(dur + .5),
                                '-vf', ','.join(vf), '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
                               stdout=subprocess.PIPE)
        s.last = np.zeros((MH, MW, 3), np.uint8)
    def frame(s, t, dur):
        b = s.p.stdout.read(MW * MH * 3)
        if len(b) == MW * MH * 3: s.last = np.frombuffer(b, np.uint8).reshape(MH, MW, 3)
        return s.last

class Card:
    # no free footage -> slow-drifting dark grid w/ big year
    def __init__(s, year):
        from PIL import ImageFont
        im = Image.new('RGB', (MW * 2, MH * 2), (20, 18, 16)); d = ImageDraw.Draw(im)
        for x in range(0, MW * 2, 60): d.line((x, 0, x, MH * 2), fill=(34, 31, 27), width=2)
        for y in range(0, MH * 2, 60): d.line((0, y, MW * 2, y), fill=(34, 31, 27), width=2)
        if year:
            f = D.font(D.FB, 420); t = str(year); w = d.textlength(t, font=f)
            d.text(((MW * 2 - w) / 2, MH - 260), t, font=f, fill=(58, 50, 38))
        s.st = Still.__new__(Still); s.st.im = im; s.st.kb = [[.45, .45, 1.6], [.55, .55, 1.8]]
    def frame(s, t, dur): return s.st.frame(t, dur)

def source(m, dur, year=None):
    if m.get('card'): return Card(year), dict(title='(no footage)', license='', page='')
    path, meta = media.get(m)
    if m.get('kind') == 'video' or path.endswith(('.mp4', '.webm', '.ogv', '.mov')):
        return Clip(path, m.get('start', 0), dur, m.get('crop')), meta
    return Still(path, m.get('kb')), meta

# ---------- audio
def synth_music(n, beats_t, ticks, dings, pad=True):
    t = np.arange(n) / SR; out = np.zeros(n, np.float32)
    # pad: Am F C G, 4s each
    prog = [[220, 261.6, 329.6], [174.6, 220, 261.6], [130.8, 196, 261.6], [196, 246.9, 293.7]]
    seg = 4.0
    for k in range(int(n / SR / seg) + 2 if pad else 0):
        a, b = int(k * seg * SR), int((k + 1) * seg * SR + SR)
        if a >= n: break
        tt = t[a:min(b, n)] - k * seg
        env = np.clip(tt / 1.2, 0, 1) * np.clip((seg + 1 - tt) / 1.0, 0, 1)
        sig = sum(np.sin(2 * np.pi * f * tt) + .5 * np.sin(2 * np.pi * f * 1.003 * tt) + .3 * np.sin(np.pi * f * tt)
                  for f in prog[k % 4])
        out[a:a + len(tt)] += (sig * env * .05).astype(np.float32)
    rng = np.random.default_rng(1)
    def burst(at, length, amp, hp=True):
        a = int(at * SR); L = int(length * SR)
        if a >= n: return
        x = rng.standard_normal(L).astype(np.float32)
        if hp: x = np.diff(x, prepend=0)
        x *= np.exp(-np.arange(L) / (L / 5)) * amp
        out[a:a + L] += x[:n - a]
    # clock tick each 0.5s, louder in countdown
    for k in np.arange(0, n / SR, .5): burst(k, .03, .05)
    for k in ticks: burst(k, .05, .35)
    # whoosh at beat changes
    for b in beats_t[1:]:
        a = int((b - .25) * SR); L = int(.5 * SR)
        if a < 0 or a + L > n: continue
        x = np.convolve(rng.standard_normal(L), np.ones(30) / 30, 'same')
        out[a:a + L] += (x * np.sin(np.linspace(0, np.pi, L)) ** 2 * .9).astype(np.float32)
    for k in dings:
        a = int(k * SR); L = min(int(1.2 * SR), n - a); tt = np.arange(L) / SR
        out[a:a + L] += ((np.sin(2 * np.pi * 1318.5 * tt) + .6 * np.sin(2 * np.pi * 1975.5 * tt))
                         * np.exp(-tt * 4) * .25).astype(np.float32)
    return out

def track(path, n):
    # decode, loop to n, fade out
    raw = subprocess.run([FF, '-loglevel', 'error', '-i', str(path), '-f', 'f32le', '-ac', '1', '-ar', str(SR), '-'],
                         capture_output=True, check=True).stdout
    a = np.frombuffer(raw, np.float32)
    a = np.tile(a, n // len(a) + 1)[:n].copy()
    f = min(n, 2 * SR); a[-f:] *= np.linspace(1, 0, f)
    return a / (np.abs(a).max() + 1e-9)

def smooth(x, win):
    # moving avg via cumsum (np.convolve too slow at this len)
    n = int(win * SR); c = np.cumsum(np.concatenate([np.zeros(n // 2 + 1), x, np.zeros(n)]))
    return ((c[n:] - c[:-n]) / n)[:len(x)].astype(np.float32)

def mix(vo, mus):
    env = smooth(np.abs(vo), .15)
    duck = np.clip(env / (env.max() * .25 + 1e-9), 0, 1)
    duck = smooth(duck, .3)
    m = vo + mus * (1 - .6 * duck)
    return m / (np.abs(m).max() + 1e-9) * .89

def write_wav(path, x):
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((x * 32767).astype(np.int16).tobytes())

def align(disp, wt):
    # display word -> spoken start time. greedy text match, else interpolate
    norm = lambda s: re.sub(r'\W', '', s.lower())
    out, j = [None] * len(disp), 0
    for i, w in enumerate(disp):
        for k in range(j, min(j + 4, len(wt))):
            if norm(wt[k]['w']) == norm(w): out[i] = wt[k]['t']; j = k + 1; break
    known = [(i, t) for i, t in enumerate(out) if t is not None] or [(0, 0.0)]
    for i in range(len(out)):
        if out[i] is None:
            prev = max((p for p in known if p[0] < i), default=known[0], key=lambda p: p[0])
            out[i] = prev[1] + .25 * (i - prev[0])
    return out

def draw_words(d, lay, rev, shown, ends, t, x, fnt, ty):
    for (wd, c, wx, wy), rt, st, en in zip(lay, rev, shown, ends):
        p = min(1, max(0, (t - st) / .12)); yy = ty + wy - (1 - p) * 6
        if rt <= t < max(en, rt + .15) and t < x['vdur']:   # spoken now -> boxed
            bb = d.textbbox((wx, yy), wd, font=fnt)
            d.rounded_rectangle((bb[0] - 10, bb[1] - 6, bb[2] + 10, bb[3] + 8), 10, fill=D.COL['y' if c == 'w' else c])
            d.text((wx, yy), wd, font=fnt, fill=(0, 0, 0))
        else: d.text((wx, yy), wd, font=fnt, fill=D.lerp(D.COL['dim'], D.COL[c], p))

# ---------- main
def render(topic_path, out_dir='out'):
    T = json.loads(Path(topic_path).read_text(encoding='utf-8'))
    if T.get('renderer') == 'bold':   # full-bleed styles
        from . import bold; return bold.render(topic_path, out_dir)
    slug = Path(topic_path).stem; out = Path(out_dir); out.mkdir(exist_ok=True)
    vname, rate = T.get('voice', 'en-US-AndrewMultilingualNeural'), T.get('rate', '+0%')

    # narration + timing
    beats, t0 = [], 0.0
    for b in T['beats']:
        words = D.parse(b['text'])
        spoken = b.get('say') or ' '.join(w for w, _ in words)
        audio, wt = voice.say(spoken, vname, rate)
        cd = b.get('countdown', 0)
        dur = len(audio) / SR + PAD + cd
        beats.append(dict(b=b, words=words, audio=audio, wt=wt, t0=t0, dur=dur, vdur=len(audio) / SR, cd=cd))
        t0 += dur
    total = t0 + .4
    n = int(total * SR); vo = np.zeros(n, np.float32)
    ticks, dings = [], []
    for x in beats:
        a = int(x['t0'] * SR); vo[a:a + len(x['audio'])] += x['audio']
        if x['cd']: ticks += [x['t0'] + x['vdur'] + PAD * .5 + k for k in range(x['cd'])]
        if x['b'].get('reveal'): dings.append(x['t0'])
    mus = synth_music(n, [x['t0'] for x in beats], ticks, dings)
    mu = T.get('music', 'bed')
    if mu == 'app':      # keep sfx only; song gets added in the yt app
        mus = synth_music(n, [x['t0'] for x in beats], ticks, dings, pad=False)
    mcredit = None; grid = None
    edit = T.get('style') == 'edit'
    if mu == 'library':  # cc-by track, credit in description
        mp, mcredit = music.pick(slug, T.get('music_track'))
        if mp: mus = synth_music(n, [x['t0'] for x in beats], ticks, dings, pad=False) + track(mp, n) * (.42 if edit else .34)
        if mp and edit:
            try: grid = np.array(music.beat_grid(mp, total))
            except Exception as e: print('  beat grid fail', e)
    elif isinstance(mu, dict):   # royalty-free file from music/
        mus = synth_music(n, [x['t0'] for x in beats], ticks, dings, pad=False) + track(mu['file'], n) * mu.get('gain', .35)
    wav = out / f'{slug}.wav'; write_wav(wav, mix(vo, mus))

    # visuals
    base = D.chrome(T['channel'])
    years = []
    for x in beats:
        y = x['b'].get('year')
        if y and y not in years: years.append(y)
    years.sort()
    credits = {}
    mp4 = out / f'{slug}.mp4'
    enc = subprocess.Popen([FF, '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                            '-s', f'{D.W}x{D.H}', '-r', str(FPS), '-i', '-', '-i', str(wav),
                            '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '22', '-pix_fmt', 'yuv420p',
                            '-c:a', 'aac', '-b:a', '192k', '-shortest', '-movflags', '+faststart', str(mp4)],
                           stdin=subprocess.PIPE)
    src = None
    stills = {}
    if edit and grid is not None:   # edit mode: every photo preloaded, cut on the music
        for k_, m_ in T['media'].items():
            try:
                s_, meta_ = source(m_, 1)
                if isinstance(s_, Clip): s_.p.kill(); continue
                stills[k_] = s_
                if meta_.get('license'): credits[meta_['title']] = meta_
            except BaseException as e: print('  edit media fail', k_, e)
    keys = list(stills)
    try:
        fi = 0
        for bi, x in enumerate(beats):
            b = x['b']; m = T['media'][b['media']]
            src, meta = source({**m, **b.get('media_opts', {})}, x['dur'], b.get('year'))
            if meta.get('license'): credits[meta['title']] = meta
            # text fit
            hook = bi == 0 or b.get('hook')
            for fs in ((58, 54, 50, 46) if hook else ()) + (D.TXT_F, 42, 38, 34):
                fnt = D.font(D.FS, fs); lh = int(fs * 1.35)
                lay, th = D.layout(x['words'], fnt, 980, lh)
                if th <= D.WIN[1] - D.TXT_Y - 20: break
            ty = D.TXT_Y + (D.WIN[1] - 20 - D.TXT_Y - th) / 2
            # word reveal times (display idx -> spoken word)
            rev = align([w for w, *_ in lay], x['wt'])
            ends = rev[1:] + [x['vdur']]
            shown = [0.0] * len(rev) if hook else rev   # hook line fully lit at frame 0
            nfr = int(round((x['t0'] + x['dur']) * FPS)) - fi
            for k in range(nfr):
                t = k / FPS; gt = x['t0'] + t
                if keys:   # edit: new photo every 2 music beats, punch + flash on the beat
                    nb = int(np.searchsorted(grid, gt, 'right'))
                    db = gt - grid[nb - 1] if nb else 1
                    st_ = stills[keys[(nb // 2) % len(keys)]]
                    mi = Image.fromarray(st_.frame((gt % 2.5), 2.5))
                    z = 1 + .08 * max(0, 1 - db / .2) ** 2
                    if z > 1.001:
                        cw, ch = MW / z, MH / z
                        mi = mi.resize((MW, MH), Image.BILINEAR, box=((MW - cw) / 2, (MH - ch) / 2, (MW + cw) / 2, (MH + ch) / 2))
                    if nb % 4 == 1 and db < .1: mi = Image.blend(mi, Image.new('RGB', mi.size, (255, 255, 255)), .35 * (1 - db / .1))
                    mi = ImageEnhance.Contrast(ImageEnhance.Color(mi).enhance(1.3)).enhance(1.12)
                    fr = base.copy()
                    sx = int(6 * np.sin(gt * 90)) if db < .12 else 0   # tiny shake on hit
                    fr.paste(mi, (D.WIN[0] + sx, D.WIN[1])); d = ImageDraw.Draw(fr)
                    py = D.WIN[1] + D.WIN[3]
                    d.rectangle((0, py - 8, int(D.W * gt / total), py), fill=D.COL['y'])
                    draw_words(d, lay, rev, shown, ends, t, x, fnt, ty)
                    if T.get('footer'):
                        ff = D.font(D.FR, 26); tw = d.textlength(T['footer'], font=ff)
                        d.text(((D.W - tw) / 2, D.WIN[1] + D.WIN[3] + 160), T['footer'], font=ff, fill=(105, 105, 105))
                    enc.stdin.write(fr.tobytes()); fi += 1
                    continue
                mf = src.frame(t, x['dur'])
                if m.get('gray'): mf = D.archival(mf, fi)
                mi = Image.fromarray(mf)
                if k < 9:   # punch-in on cut
                    z = 1 + .09 * (1 - k / 9) ** 2; cw, ch = MW / z, MH / z
                    mi = mi.resize((MW, MH), Image.BILINEAR, box=((MW - cw) / 2, (MH - ch) / 2, (MW + cw) / 2, (MH + ch) / 2))
                if bi and k < 3: mi = Image.blend(mi, Image.new('RGB', mi.size, (255, 255, 255)), (.4, .2, .08)[k])
                kind = b.get('overlay')
                if kind == 'bars':
                    mi = mi.filter(ImageFilter.GaussianBlur(6)); mi = Image.blend(mi, Image.new('RGB', mi.size), .6)
                    D.bars(mi, b['bars'], t)
                elif kind == 'quiz':
                    q = b['quiz']; rv = t if b.get('reveal') else None
                    cd = None
                    if x['cd']:
                        cs = x['vdur'] + PAD * .5; cd = x['cd'] - (t - cs) if t >= cs else None
                    D.quiz(mi, q['options'], q['answer'], t, rv, cd)
                fr = base.copy(); fr.paste(mi, D.WIN[:2]); d = ImageDraw.Draw(fr)
                if b.get('stamp'): D.stamp(d, b['stamp'])
                # progress
                py = D.WIN[1] + D.WIN[3]
                d.rectangle((0, py - 8, int(D.W * gt / total), py), fill=D.COL['y'])
                draw_words(d, lay, rev, shown, ends, t, x, fnt, ty)
                ya = b.get('year'); D.rail(d, years, years.index(ya) if ya in years else None, 0)
                if T.get('footer'):
                    ff = D.font(D.FR, 26); tw = d.textlength(T['footer'], font=ff)
                    d.text(((D.W - tw) / 2, D.WIN[1] + D.WIN[3] + 160), T['footer'], font=ff, fill=(105, 105, 105))
                enc.stdin.write(fr.tobytes()); fi += 1
            if isinstance(src, Clip): src.p.kill()
        # tail: hold last frame
        for _ in range(int(total * FPS) - fi): enc.stdin.write(fr.tobytes())
    except BaseException:
        enc.kill()
        if isinstance(src, Clip): src.p.kill()
        raise
    enc.stdin.close(); enc.wait(); wav.unlink()

    # description w/ sources + footage credits
    note = ['', 'POSTING NOTE: no song in this file. Post it from the YouTube app and add a sound there.'] if mu == 'app' else []
    lines = note + [T['title'], '', T.get('description', ''), '', 'Sources:'] + [f'- {s}' for s in T.get('sources', [])]
    if mcredit: lines += ['', mcredit]
    lines += ['', 'Footage:'] + [f"- {c['title']} — {c.get('artist') or ''} ({c['license']}) {c.get('page', '')}"
                                 for c in credits.values()]
    (out / f'{slug}.txt').write_text('\n'.join(lines), encoding='utf-8')
    return mp4
