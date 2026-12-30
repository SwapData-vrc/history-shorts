# background tracks: kevin macleod (incompetech), CC BY 4.0 -> credit line goes in description
# many of these are also in the youtube audio library
import random, hashlib, requests
from pathlib import Path

CACHE = Path(__file__).resolve().parent.parent / 'cache' / 'music'
BASE = 'https://incompetech.com/music/royalty-free/mp3-royaltyfree/'
UA = {'User-Agent': 'PastTenseShorts/1.0 (https://github.com/SwapData-vrc/history-shorts; low-volume video renderer)'}
TRACKS = ['Investigations', 'Sneaky Snitch', 'Fluffing a Duck', 'Monkeys Spinning Monkeys', 'Hep Cats',
          'Pixel Peeker Polka - faster', 'Scheming Weasel faster', 'Local Forecast - Elevator', 'Cipher',
          'Volatile Reaction', 'Wallpaper', 'Carefree']
LICENSE = 'Licensed under Creative Commons: By Attribution 4.0 License http://creativecommons.org/licenses/by/4.0/'

def credit(name): return f'Music: "{name}" Kevin MacLeod (incompetech.com). {LICENSE}'

def get(name):
    CACHE.mkdir(parents=True, exist_ok=True)
    out = CACHE / f'{name}.mp3'
    if not out.exists() or out.stat().st_size < 100000:
        r = requests.get(BASE + requests.utils.quote(name) + '.mp3', headers=UA, timeout=60)
        r.raise_for_status()
        if not r.headers.get('content-type', '').startswith(('audio', 'application/octet')): raise ValueError('not audio')
        out.write_bytes(r.content)
    return out

# cinematic / mystery beds for regular shorts
MYSTERY = ['Investigations', 'Cipher', 'Spy Glass', 'Crypto', 'Dark Fog', 'Lost Time', 'Night Vigil',
           'Hiding Your Reality', 'Interloper', 'Hidden Agenda', 'Mesmerize', 'Gathering Darkness']
TRACKS += [t for t in MYSTERY if t not in TRACKS]

EDIT_TRACKS = ['Volatile Reaction', 'Pixel Peeker Polka - faster', 'Hep Cats', 'Monkeys Spinning Monkeys']

def beat_grid(path, n_sec, sr=22050):
    # -> beat times (s) over n_sec. onset envelope + autocorr tempo (80-170 bpm) + best phase
    import subprocess, numpy as np
    from .voice import FF
    raw = subprocess.run([FF, '-loglevel', 'error', '-i', str(path), '-t', '40', '-f', 'f32le', '-ac', '1', '-ar', str(sr), '-'],
                         capture_output=True, check=True).stdout
    a = np.frombuffer(raw, np.float32)
    hop = 512; fr = len(a) // hop
    e = np.sqrt((a[:fr * hop].reshape(fr, hop) ** 2).mean(1))
    on = np.maximum(0, np.diff(e, prepend=e[0])); on -= on.mean()
    fps = sr / hop
    lags = np.arange(int(fps * 60 / 170), int(fps * 60 / 80))
    ac = np.array([np.dot(on[:-l], on[l:]) for l in lags])
    period = lags[ac.argmax()] / fps
    k = int(period * fps)
    phase = max(range(k), key=lambda p: on[p::k].sum()) / fps
    return [phase + i * period for i in range(int(n_sec / period) + 2)]

# user-picked tracks: encrypted in repo (repo is public -> no plain copy), key = MUSIC_KEY secret
PRIVATE = {'X-COOL!': ('xcool.m4a.enc', 'Music: X-COOL! (Instrumental - Ultra Slowed) - tienanh109')}

def private(name):
    import os, subprocess
    k = os.environ.get('MUSIC_KEY', '').strip()
    src = Path(__file__).resolve().parent.parent / 'assets' / 'tracks' / PRIVATE[name][0]
    if not k or not src.exists(): raise ValueError('no MUSIC_KEY / file')
    CACHE.mkdir(parents=True, exist_ok=True); out = CACHE / f'{name}.m4a'
    if not out.exists() or out.stat().st_size < 100000:
        subprocess.run(['openssl', 'enc', '-d', '-aes-256-cbc', '-pbkdf2', '-in', str(src), '-out', str(out), '-pass', 'env:MK'],
                       env={**os.environ, 'MK': k}, check=True, capture_output=True)
    return out

def pick(seed, prefer=None):
    # -> (path, credit). stable per video, tries others if a download fails
    names = TRACKS[:]; random.Random(hashlib.sha1(seed.encode()).hexdigest()).shuffle(names)
    for p in reversed(prefer if isinstance(prefer, list) else [prefer] if prefer else []):
        if p in names: names.remove(p)
        names.insert(0, p)
    for n in names:
        try: return (private(n), PRIVATE[n][1]) if n in PRIVATE else (get(n), credit(n))
        except Exception as e: print('  music fail', n, str(e)[:60])
    return None, None
