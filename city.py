# cinematic city shorts. two formats:
#   cine  hook line -> city name + nicknames, cut on the beat over drone clips / 4k photos
#   gdp   country GDP then (old photos, b&w) vs now (World Bank) -> city name + nicknames
# cities: fixed whitelist. never russian or chinese cities (incl. hong kong, macau, taipei)
import os, re, json, time, random, subprocess, requests
from pathlib import Path
import auto
from engine import media, cine
from engine.voice import FF

ROOT = Path(__file__).resolve().parent
DONE = ROOT / 'topics' / 'city_done.txt'
CHUNKS = ROOT / 'cache' / 'chunks'
UA = media.UA
GDP_SHARE = .5
TRACKS = ['Dreams Become Real', 'Mesmerizing Galaxy', 'Floating Cities', 'Lightless Dawn', 'Inspired', 'Eternal Hope']

# name: wiki article, short name on screen, nicknames (checked in nick_src at run time), world bank iso3, country label
CITIES = {
    'New York City': dict(short='New York', nick=['The Big Apple', 'The City That Never Sleeps', 'Gotham'], nick_src='Nicknames of New York City', iso='USA', cty='U.S.'),
    'Los Angeles': dict(short='Los Angeles', nick=[], iso='USA', cty='U.S.'),
    'Chicago': dict(short='Chicago', nick=['The Windy City', 'Chi-Town'], iso='USA', cty='U.S.'),
    'Miami': dict(short='Miami', nick=['The Magic City'], iso='USA', cty='U.S.'),
    'London': dict(short='London', nick=['The Big Smoke'], iso='GBR', cty='U.K.'),
    'Paris': dict(short='Paris', nick=['The City of Light'], iso='FRA', cty='France'),
    'Rome': dict(short='Rome', nick=['The Eternal City', 'Caput Mundi'], iso='ITA', cty='Italy'),
    'Venice': dict(short='Venice', nick=['The City of Canals', 'The Floating City'], iso='ITA', cty='Italy'),
    'Dubai': dict(short='Dubai', nick=['The City of Gold'], iso='ARE', cty='UAE'),
    'Singapore': dict(short='Singapore', nick=['The Lion City', 'The Little Red Dot'], iso='SGP', cty='Singapore'),
    'Tokyo': dict(short='Tokyo', nick=[], iso='JPN', cty='Japan'),
    'Seoul': dict(short='Seoul', nick=[], iso='KOR', cty='South Korea'),
    'Sydney': dict(short='Sydney', nick=['The Harbour City'], iso='AUS', cty='Australia'),
    'Toronto': dict(short='Toronto', nick=['The Six', 'Hogtown'], nick_src='Nicknames of Toronto', iso='CAN', cty='Canada'),
    'Rio de Janeiro': dict(short='Rio', nick=['The Marvelous City'], iso='BRA', cty='Brazil'),
    'Barcelona': dict(short='Barcelona', nick=['The City of Counts'], iso='ESP', cty='Spain'),
    'Cape Town': dict(short='Cape Town', nick=['The Mother City'], iso='ZAF', cty='South Africa'),
    'Edinburgh': dict(short='Edinburgh', nick=['The Athens of the North'], iso='GBR', cty='U.K.'),
    'Buenos Aires': dict(short='Buenos Aires', nick=['The Paris of South America'], iso='ARG', cty='Argentina'),
}
BANNED = re.compile(r'chin(a|ese)|russia|moscow|beijing|shanghai|shenzhen|guangzhou|hong.?kong|macau|taipei|taiwan|'
                    r'st\.? petersburg|kremlin|soviet|ussr', re.I)
BAD = re.compile(r'protest|press|panel|conference|police|interview|speech|rally|riot|lecture|covid|quarantine|pandemic|flood|storm|'
                 r'fire|crash|accident|\bwar\b|military|army|navy|election|campaign|memorial|funeral|wikimedia|oral history|meeting|'
                 r'court|\bice\b|homeless|shoot|attack|explosion|terror|9.?11|strike|parade|march|vigil|demonstrat|arrest|mayor|'
                 r'senator|president|minister|secretary|ceremony|church|mosque|temple|cemetery|prison|hospital|label|diagram|map\b', re.I)
NB = chr(160)   # no-break space
LIC_OK = re.compile(r'^(CC BY(-SA)? [0-9.]+|CC0|Public domain)', re.I)
HOOKS = ['"bro one day we should go to {s}"', 'POV: you finally made it to {s}', '"you said you\'d visit {s} one day"',
         'tell me a city better than {s}. i\'ll wait', 'no filter needed. this is {s}', '{s} doesn\'t look real']

def words(city): return [w for w in re.findall(r'[a-z]{3,}', city.lower()) if w not in ('city', 'the', 'new')] or [city.lower()]

def full_text(title):
    j = auto.wiki(action='query', prop='extracts', explaintext=1, titles=title, redirects=1)
    return next(iter(j['query']['pages'].values())).get('extract', '')

def nicknames(city, c):
    # keep only nicknames the source article states
    try: low = full_text(c.get('nick_src', city)).lower()
    except Exception: return []
    return [n for n in c['nick'] if re.sub(r'^the ', '', n.lower()) in low]

# ---------- data
def gdp(iso):
    # -> [(year, current US$)] world bank NY.GDP.MKTP.CD
    for i in range(4):
        try:
            r = requests.get(f'https://api.worldbank.org/v2/country/{iso}/indicator/NY.GDP.MKTP.CD',
                             params=dict(format='json', per_page=100), timeout=60).json()
            return sorted((int(x['date']), float(x['value'])) for x in r[1] if x['value'])
        except Exception as e: print('  world bank retry', str(e)[:60]); time.sleep(5 * (i + 1))
    return []

# ---------- footage
def commons_search(q, n=50, video=True):
    for i in range(4):   # commons 429s bursts -> backoff
        try:
            r = requests.get(media.API, params=dict(action='query', generator='search', gsrsearch=q + (' filetype:video' if video else ' filetype:bitmap'),
                             gsrnamespace=6, gsrlimit=n, prop='imageinfo', iiprop='size|extmetadata|url', format='json'), headers=UA, timeout=40).json()
            if 'error' in r: raise RuntimeError(str(r['error'].get('code')))   # e.g. cirrussearch-too-busy -> json, not http error
            break
        except Exception as e: print('  commons search retry', str(e)[:40]); time.sleep(8 * (i + 1))
    else: return []
    out = []
    for p in (r.get('query') or {}).get('pages', {}).values():
        ii = (p.get('imageinfo') or [{}])[0]; m = ii.get('extmetadata', {})
        lic = media._strip((m.get('LicenseShortName') or {}).get('value', ''))
        out.append(dict(title=p['title'], url=ii.get('url', ''), w=ii.get('width', 0), h=ii.get('height', 0), dur=ii.get('duration') or 0, size=ii.get('size', 0),
                        lic=lic, page=ii.get('descriptionurl'), artist=media._strip((m.get('Artist') or {}).get('value', ''))[:120]))
    return out

def ok_title(t, city):
    return (any(w in t.lower() for w in words(city)) and not BAD.search(t) and not BANNED.search(t))

def transcodes(c):
    # commons transcode urls, best first: .../commons/transcoded/a/ab/F.webm/F.webm.2160p.vp9.webm
    u = c['url'].split('?')[0]; m = re.match(r'(https://upload\.wikimedia\.org/wikipedia/commons/)(\w/\w\w/)([^/]+)$', u)
    if not m: return [u]
    base = f'{m[1]}transcoded/{m[2]}{m[3]}/{m[3]}'
    return [f'{base}.{r}p.vp9.webm' for r in (2160, 1440, 1080) if c['h'] >= r] + [u]

def chunk(url, start, d, out, fx=.5, portrait=False):
    # cut d seconds from a remote video -> local 1080x1920 h264, no audio
    vf = (f'scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920' if portrait else
          f'crop=ih*9/16:ih:(iw-ih*9/16)*{fx:.2f}:0,scale=1080:1920:flags=lanczos')
    net = ['-user_agent', UA['User-Agent'], '-rw_timeout', '30000000'] if str(url).startswith('http') else []
    subprocess.run([FF, '-loglevel', 'error', '-y', *net, '-ss', f'{start:.1f}', '-i', url,
                    '-t', f'{d:.1f}', '-an', '-vf', vf + ',fps=30', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '16', str(out)],
                   check=True, timeout=300)
    if not out.exists() or out.stat().st_size < 50000: out.unlink(missing_ok=True); raise RuntimeError('empty chunk')

def commons_clips(city, k=4, per=2):
    # 4k/1080p cc drone + timelapse clips of the city -> local vertical chunks
    seen, cands = set(), []
    for q in (f'{city} aerial', f'{city} timelapse', f'{city} skyline', f'{city} drone'):
        for c in commons_search(q):
            if c['title'] in seen: continue
            seen.add(c['title'])
            if c['h'] >= 1080 and c['dur'] >= 20 and LIC_OK.match(c['lic']) and ok_title(c['title'], city): cands.append(c)
    random.shuffle(cands); out = []
    CHUNKS.mkdir(parents=True, exist_ok=True)
    for c in cands[:k]:
        urls = transcodes(c)
        for j in range(per):
            s = random.uniform(.08, .85) * c['dur']
            p = CHUNKS / f"{abs(hash((c['title'], int(s)))) % 10**10}.mp4"
            for url in urls[:]:
                time.sleep(4)   # upload.wikimedia.org 429s bursts from runner ips
                try:
                    chunk(url, s, 6.5, p, random.choice([.3, .5, .7]))
                    out.append(({'chunk': str(p), 'meta': dict(title=c['title'], license=c['lic'], artist=c['artist'], page=c['page'])}, p)); break
                except Exception as e:
                    print('  chunk fail', url[-40:], str(e)[:60]); time.sleep(15)
                    try: chunk(url, s, 6.5, p); out.append(({'chunk': str(p), 'meta': dict(title=c['title'], license=c['lic'], artist=c['artist'], page=c['page'])}, p)); break
                    except Exception: urls.remove(url)
        print('  clip', c['title'][:70], flush=True)
    return out

def pexels_clips(city, k=6):
    # optional: free pexels videos when PEXELS_API_KEY is set (pexels license, credit given anyway)
    key = os.environ.get('PEXELS_API_KEY', '').strip()
    if not key: return []
    try:
        r = requests.get('https://api.pexels.com/videos/search', params=dict(query=f'{city} city', orientation='portrait', size='large', per_page=40),
                         headers={'Authorization': key}, timeout=30).json()
    except Exception as e: print('  pexels fail', str(e)[:60]); return []
    vids = [v for v in r.get('videos', []) if ok_title(v.get('url', ''), city) and v.get('duration', 0) >= 5]
    random.shuffle(vids); out = []
    CHUNKS.mkdir(parents=True, exist_ok=True)
    for v in vids[:k]:
        fs = sorted([f for f in v['video_files'] if f.get('height') and f['height'] >= 1920 and f.get('file_type') == 'video/mp4'], key=lambda f: f['height'])
        if not fs: continue
        p = CHUNKS / f"px{v['id']}.mp4"
        try: chunk(fs[0]['link'], min(1, v['duration'] * .1), min(7, v['duration'] - 1), p, portrait=True)
        except Exception as e: print('  pexels chunk fail', str(e)[:60]); continue
        out.append(({'chunk': str(p), 'meta': dict(pexels=True, title=v['url'], artist=(v.get('user') or {}).get('name'), page=v['url'])}, p))
    return out

def commons_photos(city, k=8, years=None):
    # big cc photos of the city. years=(a,b): only files whose title names a year in range (old photos)
    seen, cands = set(), []
    qs = ([f'{city} {y}' for y in range(years[0], years[1] + 1, 3)] + [f'{city} {years[0] // 10 * 10}s'] if years else
          [f'{city} skyline', f'{city} night', f'{city} aerial view', f'{city} panorama'])
    for q in qs:
        for c in commons_search(q, 50, video=False):
            if c['title'] in seen: continue
            seen.add(c['title'])
            if not (re.search(r'\.jpe?g$', c['title'], re.I) and LIC_OK.match(c['lic']) and ok_title(c['title'], city)): continue
            if years:
                ys = [int(y) for y in re.findall(r'(?<!\d)(19\d\d)(?!\d)', c['title'])]
                if not ys or not all(years[0] <= y <= years[1] for y in ys) or c['w'] < 900: continue
            elif c['w'] < 3000 or c['h'] < 1700 or re.search(r'(?<!\d)1[89]\d\d(?!\d)|\bc\.? ?1[89]', c['title']): continue
            cands.append(c)
    random.shuffle(cands); out = []
    for c in cands:
        if len(out) >= k: break
        try: path, _ = media.fetch(c['title'], 3840 if c['w'] > c['h'] else 1920, tries=3); out.append(({'commons': c['title'], 'width': 3840 if c['w'] > c['h'] else 1920}, path))
        except BaseException as e: print('  photo fail', c['title'][:50], str(e)[:60])
    return out

# ---------- build
def pick_city():
    done = DONE.read_text(encoding='utf-8').splitlines() if DONE.exists() else []
    recent = set(done[-(len(CITIES) - 3):])
    left = [c for c in CITIES if c not in recent] or list(CITIES)
    c = random.choice(left)
    with DONE.open('a', encoding='utf-8') as f: f.write(c + '\n')
    return c

def make(city=None, fmt=None):
    city = city or pick_city(); c = CITIES[city]
    assert not BANNED.search(city)
    fmt = fmt or ('gdp' if random.random() < GDP_SHARE else 'cine')
    s = c['short']; nick = nicknames(city, c)
    print(f'  city: {city} ({fmt}) nicknames: {nick}', flush=True)
    pool = pexels_clips(city) + commons_clips(city)
    pool += commons_photos(city, max(4, 10 - len(pool)))
    if len(pool) < 4: print('  not enough footage'); return None
    media_d = {f'm{i}': src for i, (src, _) in enumerate(pool)}
    vids = [k for k, (src, _) in zip(media_d, pool) if 'chunk' in src]; rest = [k for k in media_d if k not in vids]
    order = vids + rest if len(vids) >= 4 else [k for pair in zip(rest, vids + rest) for k in pair]   # clips first, else mix
    order = list(dict.fromkeys(order + list(media_d)))
    sources, desc = [], ''
    parts = []
    if fmt == 'gdp':
        g = gdp(c['iso'])
        if len(g) < 30 or g[0][0] > 1975: fmt = 'cine'
        else:
            (y0, v0), (y1, v1) = g[0], g[-1]
            old = commons_photos(city, 3, (y0 - 3, y0 + 6))
            if not old: print('  no old photos -> cine'); fmt = 'cine'
            else:
                for i, (src, _) in enumerate(old): media_d[f'o{i}'] = src
                lab = f"{c['cty']}'s GDP" if c['cty'] == s else f"{c['cty']} GDP"
                parts = [dict(beats=8, media=[f'o{i}' for i in range(len(old))], bw=True, cut=4,
                              texts=[dict(t=f'{lab} in {y0}', kind='label'), dict(t='', kind='num', v=v0, at=1)]),
                         dict(beats=8, media=order[:4], texts=[dict(t=f'{lab} in {y1}', kind='label'), dict(t='', kind='num', v=v1, at=1)])]
                desc = (f"{c['cty']} GDP: {cine.money(v0).lower()} in {y0}, {cine.money(v1).lower()} in {y1}. "
                        "World Bank, current US dollars (not adjusted for inflation).")
                sources.append(f"World Bank, GDP (current US$) {c['iso']}: https://data.worldbank.org/indicator/NY.GDP.MKTP.CD?locations={c['iso'][:2]}")
                title = f'{s}: {y0} vs {y1} #shorts'
                rest_media = order[4:] or order
    if fmt == 'cine':
        hook = random.choice(HOOKS).format(s=s.replace(' ', NB))   # keep the name on one line
        parts = [dict(beats=8, media=order[:3], texts=[dict(t=hook, kind='hook')])]
        title = hook.strip('"').replace(NB, ' ') + ' #shorts'
        rest_media = order[3:] or order
    parts.append(dict(beats=8, media=rest_media[:4], texts=[dict(t=s, kind='title')] + ([dict(t=nick[0], kind='sub', at=1)] if nick else [])))
    tail = rest_media[4:] or rest_media
    if len(nick) > 1: parts.append(dict(beats=8, media=tail[:4], texts=[dict(t=nick[1], kind='big')]))
    else: parts.append(dict(beats=4, media=tail[:2], flash=False))
    if nick: sources.append(f"Nicknames: {c.get('nick_src', city)} — Wikipedia: https://en.wikipedia.org/wiki/{c.get('nick_src', city).replace(' ', '_')}")
    tagn = re.sub(r'\W', '', s.lower()); nk = ' — ' + ', '.join(nick) if nick else ''
    T = {'title': title, 'channel': auto.CH, 'renderer': 'cine', 'auto': True, 'category': 'city', 'music': 'library',
         'music_track': 'X-COOL!' if os.environ.get('MUSIC_KEY', '').strip() else random.choice(TRACKS), 'music_alt': random.sample(TRACKS, 4), 'media': media_d, 'parts': parts,
         'description': (desc + '\n\n' if desc else '') + f"{s}{nk}.\n\n#{tagn} #cinematic #travel #citylife",
         'sources': sources}
    slug = f"city-{re.sub(r'[^a-z]+', '-', s.lower()).strip('-')}-{time.strftime('%Y%m%d-%H%M')}"
    p = ROOT / 'topics' / 'auto' / f'{slug}.json'; p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(T, indent=2, ensure_ascii=False), encoding='utf-8')
    print('  city script ->', p.name, flush=True)
    try: return cine.render(str(p), str(ROOT / 'out'))
    except BaseException:
        for f in (ROOT / 'out').glob(slug + '.*'): f.unlink(missing_ok=True)
        raise

if __name__ == '__main__':
    import sys
    print(make(sys.argv[1] if len(sys.argv) > 1 else None, sys.argv[2] if len(sys.argv) > 2 else None))
