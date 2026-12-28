# view feedback: what got views -> more of that
#   topics/posted.tsv  id \t topic \t category \t posted_unix \t title   (one row per upload)
#   topics/stats.json  {id: [views, checked_unix]}
#   python stats.py    refresh + print table
import json, math, random, time, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
POSTED = ROOT / 'topics' / 'posted.tsv'
STATS = ROOT / 'topics' / 'stats.json'

def rows():
    if not POSTED.exists(): return []
    out = []
    for l in POSTED.read_text(encoding='utf-8').splitlines():
        p = l.split('\t')
        if len(p) >= 5 and not l.startswith('#'):
            out.append(dict(id=p[0], topic=p[1], cat=p[2], t=float(p[3]), title=p[4], kind=p[5] if len(p) > 5 else ''))
    return out

def record(vid, topic, cat, title, kind=''):
    POSTED.parent.mkdir(exist_ok=True)
    with POSTED.open('a', encoding='utf-8') as f:
        f.write(f'{vid}\t{topic}\t{cat}\t{int(time.time())}\t{title}\t{kind}\n')

def _api_views(ids):
    # needs youtube.readonly in token; upload-only token -> 403 -> fall back
    import publish
    from googleapiclient.discovery import build
    yt = build('youtube', 'v3', credentials=publish.creds())
    out = {}
    for i in range(0, len(ids), 50):
        r = yt.videos().list(part='statistics', id=','.join(ids[i:i + 50])).execute()
        for it in r.get('items', []): out[it['id']] = int(it['statistics'].get('viewCount', 0))
    return out

def _ytdlp_views(ids):
    import yt_dlp
    out = {}
    with yt_dlp.YoutubeDL(dict(quiet=True, skip_download=True, no_warnings=True)) as y:
        for i in ids:
            try:
                v = y.extract_info(f'https://www.youtube.com/shorts/{i}', download=False).get('view_count')
                if v is not None: out[i] = int(v)
            except Exception as e: print('  views fail', i, str(e)[:80])
    return out

def refresh():
    st = json.loads(STATS.read_text()) if STATS.exists() else {}
    ids = [r['id'] for r in rows()]
    if not ids: return st
    try: got = _api_views(ids)
    except (Exception, SystemExit) as e: print('  api views n/a:', str(e)[:80]); got = {}
    miss = [i for i in ids if i not in got]
    if miss: got.update(_ytdlp_views(miss))
    now = int(time.time())
    for i, v in got.items(): st[i] = [v, now]
    STATS.write_text(json.dumps(st, indent=0))
    return st

def scored(st=None):
    # views per hour since upload, ignores videos < 3h old (too early to tell)
    st = st if st is not None else (json.loads(STATS.read_text()) if STATS.exists() else {})
    out = []
    for r in rows():
        if r['id'] not in st: continue
        v, chk = st[r['id']]; hrs = (chk - r['t']) / 3600
        if hrs < 3: continue
        out.append(dict(r, views=v, rate=v / hrs))
    return sorted(out, key=lambda r: -r['rate'])

def cat_weights(order, sc=None):
    # mean log rate per category, unseen cats get the overall mean so they still get tried
    sc = scored() if sc is None else sc
    by = {}
    for r in sc: by.setdefault(r['cat'], []).append(math.log1p(r['rate']))
    allm = sum(sum(v) for v in by.values()) / max(1, sum(len(v) for v in by.values()))
    return {c: math.exp(sum(by[c]) / len(by[c]) if c in by else allm) for c in order}

def pick_cat(order, explore=.15):
    sc = scored()
    if len(sc) < 3 or random.random() < explore: return random.choice(order), 'explore'
    w = cat_weights(order, sc)
    return random.choices(order, weights=[w[c] ** .5 for c in order])[0], 'by views'   # sqrt: lean in, don't go all-in

def winners(k=3, min_views=20):
    return [r for r in scored() if r['views'] >= min_views and r['cat'] not in ('memes', 'show', 'longmemes', 'city')][:k]

def related(topic, n=20):
    # wikipedia "morelike" search -> similar articles to a hit topic
    import auto
    try:
        j = auto.wiki(action='query', list='search', srsearch=f'morelike:{topic}', srlimit=n, srnamespace=0)
        ts = [x['title'] for x in j['query']['search']]
    except Exception as e: print('  related fail', str(e)[:60]); return []
    bad = re.compile(r'^(List|Lists|Outline|Index|Timeline|Glossary) |disambiguation|\(album\)|\(song\)|\d{4} in ', re.I)
    key = {w.lower() for w in re.findall(r'[A-Za-z]{4,}', topic)}   # skip near-copies (wright flyer ii, iii...)
    return [t for t in ts if not bad.search(t) and not auto.BAD_TITLE.search(t) and not auto.BLOCK.search(t)
            and not key & {w.lower() for w in re.findall(r'[A-Za-z]{4,}', t)}]

if __name__ == '__main__':
    st = refresh()
    for r in scored(st):
        print(f"{r['views']:>7} views  {r['rate']:7.1f}/h  {r['cat']:<13} {r['title']}")
