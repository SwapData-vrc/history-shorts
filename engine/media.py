# commons fetch + cache + credits
import json, hashlib, re, time, requests
from pathlib import Path

UA = {'User-Agent': 'PastTenseShorts/1.0 (https://github.com/SwapData-vrc/history-shorts; low-volume video renderer)'}
API = 'https://commons.wikimedia.org/w/api.php'
CACHE = Path(__file__).resolve().parent.parent / 'cache'

def _strip(html):
    html = re.sub(r'<style[^>]*>.*?</style>', '', html or '', flags=re.S)
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', html)).strip()

def info(title, width=None):
    p = dict(action='query', prop='imageinfo', iiprop='url|size|extmetadata|mediatype',
             titles=title, format='json')
    if width: p['iiurlwidth'] = width
    r = requests.get(API, params=p, headers=UA, timeout=30).json()
    pg = next(iter(r['query']['pages'].values()))
    if 'imageinfo' not in pg: raise SystemExit(f'not on commons: {title}')
    ii = pg['imageinfo'][0]; m = ii.get('extmetadata', {})
    return dict(title=title, url=ii.get('thumburl') or ii['url'], page=ii.get('descriptionurl'),
                w=ii['width'], h=ii['height'], dur=ii.get('duration'),
                license=_strip(m.get('LicenseShortName', {}).get('value')),
                artist=_strip(m.get('Artist', {}).get('value'))[:120])

def fetch(title, width=None, tries=6):
    # -> (local path, meta). still imgs pulled as thumb @width
    CACHE.mkdir(exist_ok=True)
    key = hashlib.sha1(f'{title}|{width}'.encode()).hexdigest()[:12]
    meta_p = CACHE / f'{key}.json'
    if meta_p.exists():
        meta = json.loads(meta_p.read_text())
        if Path(meta['path']).exists(): return meta['path'], meta
    meta = info(title, width)
    ext = Path(meta['url'].split('?')[0]).suffix or '.bin'
    out = CACHE / f'{key}{ext}'
    for i in range(tries):  # upload.wm 429s bursts -> backoff
        with requests.get(meta['url'], headers=UA, stream=True, timeout=120) as r:
            if r.status_code == 429:
                if i < tries - 1: time.sleep(int(r.headers.get('Retry-After', 0) or 0) or 15 * (i + 1))
                continue
            r.raise_for_status()
            with open(out, 'wb') as f:
                for ch in r.iter_content(1 << 16): f.write(ch)
            break
    else: raise SystemExit(f'rate limited: {title}')
    meta['path'] = str(out)
    meta_p.write_text(json.dumps(meta, indent=1))
    return str(out), meta

def search(q, n=10, video=True):
    # helper for scouting new topics
    s = q + (' filetype:video' if video else '')
    r = requests.get(API, params=dict(action='query', list='search', srsearch=s, srnamespace=6,
                     srlimit=n, format='json'), headers=UA, timeout=30).json()
    return [x['title'] for x in r.get('query', {}).get('search', [])]

# --- NASA image/video library (public domain, no key)
NASA = 'https://images-api.nasa.gov'

def nasa(nasa_id, size='medium'):
    import urllib.parse as up
    CACHE.mkdir(exist_ok=True)
    key = hashlib.sha1(f'nasa|{nasa_id}|{size}'.encode()).hexdigest()[:12]
    meta_p = CACHE / f'{key}.json'
    if meta_p.exists():
        meta = json.loads(meta_p.read_text())
        if Path(meta['path']).exists(): return meta['path'], meta
    items = requests.get(f'{NASA}/asset/{up.quote(nasa_id)}', headers=UA, timeout=30).json()['collection']['items']
    hrefs = [x['href'] for x in items]
    url = next((h for h in hrefs if f'~{size}.' in h), hrefs[0]).replace('http://', 'https://')
    out = CACHE / f'{key}{Path(url).suffix}'
    with requests.get(up.quote(url, safe=':/~'), headers=UA, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(out, 'wb') as f:
            for ch in r.iter_content(1 << 16): f.write(ch)
    meta = dict(title=nasa_id, path=str(out), page=f'https://images.nasa.gov/details/{up.quote(nasa_id)}',
                license='Public domain (NASA)', artist='NASA')
    meta_p.write_text(json.dumps(meta, indent=1))
    return str(out), meta

def _dl(url, out):
    with requests.get(url, headers=UA, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(out, 'wb') as f:
            for ch in r.iter_content(1 << 16): f.write(ch)

def _cached(tag):
    CACHE.mkdir(exist_ok=True)
    key = hashlib.sha1(tag.encode()).hexdigest()[:12]
    mp = CACHE / f'{key}.json'
    if mp.exists():
        m = json.loads(mp.read_text())
        if Path(m['path']).exists(): return key, mp, m
    return key, mp, None

# --- internet archive item file. license must be given in topic (ia rarely tags it)
def ia(ident, fname, license, artist=''):
    key, mp, m = _cached(f'ia|{ident}|{fname}')
    if m: return m['path'], m
    out = CACHE / f'{key}{Path(fname).suffix}'
    _dl(f'https://archive.org/download/{ident}/{fname}', out)
    m = dict(title=f'{ident}/{fname}', path=str(out), page=f'https://archive.org/details/{ident}',
             license=license, artist=artist)
    mp.write_text(json.dumps(m, indent=1)); return str(out), m

# --- yt-dlp, ONLY for videos whose uploader set a CC license (checked here)
def ytdlp(url, artist='', license=None):
    # license: stated in topic w/ where it was confirmed (yt no longer exposes it)
    import yt_dlp, imageio_ffmpeg
    key, mp, m = _cached(f'yt|{url}')
    if m: return m['path'], m
    opts = dict(quiet=True, outtmpl=str(CACHE / f'{key}.%(ext)s'), format='bv*[height<=1080]+ba/b',
                merge_output_format='mp4', ffmpeg_location=imageio_ffmpeg.get_ffmpeg_exe(),
                remote_components=['ejs:github'])
    with yt_dlp.YoutubeDL(opts) as y:
        i = y.extract_info(url, download=False)
        lic = license or i.get('license') or ''
        if 'creative commons' not in lic.lower(): raise SystemExit(f'not CC licensed, refusing: {url} ({lic!r})')
        y.download([url])
    out = next(CACHE.glob(f'{key}.mp4'))
    m = dict(title=i.get('title'), path=str(out), page=url, license=lic, artist=artist or i.get('uploader', ''))
    mp.write_text(json.dumps(m, indent=1)); return str(out), m

def get(src):
    # src: commons | nasa | ia | yt | file (local, own art)
    if 'file' in src and 'ia' not in src: return src['file'], dict(title=Path(src['file']).name, license='', page='')
    if 'nasa' in src: return nasa(src['nasa'], src.get('size', 'medium'))
    if 'ia' in src: return ia(src['ia'], src['file'], src['license'], src.get('artist', ''))
    if 'yt' in src: return ytdlp(src['yt'], src.get('artist', ''), src.get('license'))
    return fetch(src['commons'], src.get('width'))
