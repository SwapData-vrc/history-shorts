# background tracks: kevin macleod (incompetech), CC BY 4.0 -> credit line goes in description
# many of these are also in the youtube audio library
import random, hashlib, requests
from pathlib import Path

CACHE = Path(__file__).resolve().parent.parent / 'cache' / 'music'
BASE = 'https://incompetech.com/music/royalty-free/mp3-royaltyfree/'
UA = {'User-Agent': 'HistoryShortsEngine/0.1 (personal educational video renderer; low volume)'}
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

def pick(seed, prefer=None):
    # -> (path, credit). stable per video, tries others if a download fails
    names = TRACKS[:]; random.Random(hashlib.sha1(seed.encode()).hexdigest()).shuffle(names)
    if prefer in names: names.remove(prefer); names.insert(0, prefer)
    for n in names:
        try: return get(n), credit(n)
        except Exception as e: print('  music fail', n, str(e)[:60])
    return None, None
