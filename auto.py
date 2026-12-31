# fully automatic: pick topic -> wiki text -> local llm script -> fact check -> footage -> render -> queue
#   python auto.py            make 1
#   python auto.py -n 5       make 5
#   python auto.py -t "Moon tree"   specific article
import json, random, re, sys, argparse, traceback, requests
from pathlib import Path
from engine import media
from engine.render import render

ROOT = Path(__file__).resolve().parent
UA = media.UA
WIKI = 'https://en.wikipedia.org/w/api.php'
OLLAMA = 'http://127.0.0.1:11434/api/generate'
MODEL = 'gemma3:4b'
DONE = ROOT / 'topics' / 'auto_done.txt'
SEEDS = ROOT / 'topics' / 'seeds.txt'
CH = {'name': 'Past Tense', 'handle': '@pasttense'}
BLOCK = re.compile(r'\b(drugs?|narcotics?|cocaine|heroin|opium|methamphetamine|cannabis|marijuana|LSD|alcohol\w*|beer|wine|'
                   r'whiske?y|liquor|vodka|tobacco|cigarettes?|smoking|sex|sexual\w*|porn\w*|nude|nudity|naked|rape\w*|'
                   r'murder\w*|suicide|massacre\w*|genocide|tortur\w*|executions?|executed|terroris\w*|nazis?|hitler|'
                   r'holocaust|slaves?|slavery|lynch\w*|cannibal\w*|serial killer|abuse\w*|prostitut\w*|stripper|'
                   r'erotic\w*|gore|corpses?|decapitat\w*|mutilat\w*)\b', re.I)
UNUSUAL_OK = ['History', 'Places and infrastructure', 'Mathematics and numbers', 'Language', 'Science',
              'Technology, inventions and products', 'Popular culture, entertainment and the arts', 'Food', 'Sports', 'Folklore']
SKIP_SECTION = re.compile(r'sexual|patients|medicine|death|crime|drug|disease', re.I)

# ---------- topics
def wiki(**p):
    import time
    for i in range(5):  # wiki throttles bursts
        r = requests.get(WIKI, params=dict(format='json', **p), headers=UA, timeout=30)
        try: return r.json()
        except ValueError: time.sleep(5 * (i + 1))
    raise RuntimeError(f'wikipedia api failing ({r.status_code})')

def unusual():
    # niche pool: only the bold row titles of wikipedia's "unusual articles" lists, safe sections only
    import time
    cache = ROOT / 'cache' / 'unusual.json'
    if cache.exists() and time.time() - cache.stat().st_mtime < 7 * 86400:
        return json.loads(cache.read_text(encoding='utf-8'))
    out = []
    for sub in UNUSUAL_OK:
        try: w = wiki(action='parse', page=f'Wikipedia:Unusual articles/{sub}', prop='wikitext')['parse']['wikitext']['*']
        except Exception: continue
        sec = ''
        for line in w.splitlines():
            h = re.match(r'^=+\s*(.*?)\s*=+$', line)
            if h: sec = h.group(1); continue
            if SKIP_SECTION.search(sec): continue
            m = re.search(r"'''\[\[([^\]|#]+)", line)
            if m: out.append(m.group(1).strip())
        time.sleep(1)
    cache.parent.mkdir(exist_ok=True); cache.write_text(json.dumps(out), encoding='utf-8')
    return out

CUR_CAT = ''
SPICY = re.compile(r'\b(secret\w*|joke\w*|accident\w*|banned|illegal|forbidden|first|only|never|nobody|everyone|mystery|mysterious|hidden|cursed|curse|lied|lie|fake|hoax|world.s|record|biggest|largest|oldest|richest)\b', re.I)
BAD_TITLE = re.compile(r'death|dead|killed|kill|murder|crime|disaster|war crime|conspirac|insemination|sexual|mating|genital|penis|vagin|breast|orgasm|fetish|erotic|nude|brothel|drug|alcohol|beer|wine|cannabis|suicide|torture', re.I)

def seeds():
    # seeds.txt: "## category" headers, one wiki title per line
    cats, cur = {}, 'misc'
    for l in SEEDS.read_text(encoding='utf-8').splitlines():
        l = l.strip()
        if l.startswith('##'): cur = l.strip('# ').lower(); continue
        if l and not l.startswith('#'): cats.setdefault(cur, []).append(l)
    return cats

def views(titles):
    # 60-day wikipedia pageviews = popularity proxy. cached 1 day
    import time, datetime as dt
    cp = ROOT / 'cache' / 'pageviews.json'; cp.parent.mkdir(exist_ok=True)
    c = json.loads(cp.read_text()) if cp.exists() else {}
    now = time.time(); end = dt.date.today(); start = end - dt.timedelta(days=60)
    from concurrent.futures import ThreadPoolExecutor
    def get(t):
        u = ('https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user/'
             f"{requests.utils.quote(t.replace(' ', '_'), safe='')}/daily/{start:%Y%m%d}/{end:%Y%m%d}")
        for i in range(3):
            try:
                r = requests.get(u, headers=UA, timeout=15)
                if r.status_code == 429: time.sleep(2 + 2 * i); continue
                return t, sum(x['views'] for x in r.json().get('items', []))
            except Exception: time.sleep(1)
        return t, None
    todo = [t for t in titles if not (t in c and now - c[t][1] < 86400)]
    with ThreadPoolExecutor(4) as ex:
        for t, v in ex.map(get, todo):
            if v is not None: c[t] = [v, now]   # failures not cached -> retried next run
    cp.write_text(json.dumps(c))
    return {t: c.get(t, [0])[0] for t in titles}

from engine.music import MYSTERY
FOCUS = ['internet', 'gaming', 'pop culture', 'sports']
TOPIC_CAT = {}
TAGS = {'internet': '#internethistory #memes #history', 'gaming': '#gaming #retrogaming #gaminghistory',
        'pop culture': '#popculture #history #facts', 'famous events': '#history #historyfacts #facts',
        'sports': '#sports #football #tennis #sportshistory', 'niche': '#weirdhistory #facts #didyouknow', 'film': '#film #moviehistory #movies', 'music': '#music #musichistory',
        'history': '#history #historyfacts', 'human impact': '#history #science #facts'}   # topic -> category it was picked from

def pick(n, cat=None):
    # category weighted by our own views (25% explore), half the time chase "more like" our hits,
    # rank unused topics by wikipedia popularity, weighted pick from the top
    import stats
    done = set(DONE.read_text(encoding='utf-8').splitlines()) if DONE.exists() else set()
    cats = seeds()
    cats['niche'] = cats.get('niche', []) + [t for t in unusual() if not BLOCK.search(t) and not BAD_TITLE.search(t)]
    order = [c for c in FOCUS if c in cats]   # only what the audience showed up for (was all 9 categories)
    global CUR_CAT
    why = 'given'
    if not cat: cat, why = stats.pick_cat(order)
    CUR_CAT = cat
    out = []
    win = [w for w in stats.winners() if w['cat'] in FOCUS] or stats.winners()
    if win and cat != 'sports' and random.random() < .65:   # adapt: topics like what already got views (sports slots stay sports)
        w = random.choice(win)
        rel = [t for t in stats.related(w['topic']) if t not in done]
        if rel:
            v = views(rel); rel = sorted(rel, key=lambda t: -v[t])[:6]
            CUR_CAT = w['cat']; out += rel
            for t in rel: TOPIC_CAT[t] = w['cat']
            print(f"like hit: {w['title']} ({w['views']} views) -> " + ', '.join(rel[:3]))
    print(f'category: {cat} ({why})')
    for c in [cat] if cat == 'sports' else [cat] + [x for x in order if x != cat] + [x for x in ('film', 'music', 'famous events', 'human impact', 'history') if x in cats and x not in order]:   # fall through if category used up (focus cats first)
        pool = [t for t in cats.get(c, []) if t not in done]
        if c == 'niche': pool = random.sample(pool, min(30, len(pool)))
        if not pool: continue
        v = views(pool)
        ranked = sorted(pool, key=lambda t: -v[t])
        top = ranked[:8]; random.shuffle(top)
        add = sorted(top, key=lambda t: -v[t] * random.uniform(.6, 1.4)) + ranked[8:]
        for t in add: TOPIC_CAT.setdefault(t, c)
        out += add
        print(f'category: {c} | top: ' + ', '.join(f'{t} ({v[t]:,})' for t in ranked[:3]))
        if len(out) >= n * 6: break
    return out

def article(title):
    j = wiki(action='query', prop='extracts|pageimages', explaintext=1, titles=title, redirects=1, piprop='original')
    pg = next(iter(j['query']['pages'].values()))
    txt = re.split(r'\n==\s*(See also|References|Notes|External links|Further reading)\s*==', pg.get('extract', ''))[0]
    return pg.get('title', title), txt[:9000], (pg.get('original') or {}).get('source')

# ---------- script
PROMPT = '''You write scripts for a 25-second educational YouTube Short. Use ONLY facts stated in the SOURCE text. Do not add any fact, number, name or date that is not in the SOURCE.
Plain wording, short punchy sentences, like a funny friend telling you a surprising fact. Light and playful, never mean.
Lead with the strangest, least-known specific detail in the SOURCE, not the basic summary everyone already knows. No hype words (no "insane", "mind-blowing", "you won't believe").
Make it intriguing, like a small mystery: the hook raises a question the viewer wants answered, the beats build toward the answer, and the last beat gives the surprising explanation. Best is an unexpected link between two everyday things, e.g. "Why Britain's power grid fears half-time" (millions put the kettle on at once).

Return JSON with these keys:
"title": video title under 60 characters, no emojis. Either a "Why ..." / "How ..." question the video answers, or state the most surprising fact plainly, with a specific number or name from the SOURCE, e.g. "The first YouTube video is 19 seconds long" or "The song that was copyrighted for 80 years". Not vague like "A Sea Disappeared"
"hook": max 12 words. This is the first line viewers see and decides if they keep watching. Good hook patterns: an open question ("Why does every match make the lights flicker?"), a contrast ("X was invented to do Y, not Z"), a specific number ("It took 2,000 people to..."), something familiar with a surprising origin ("Your ... started as ..."). Do not start with "Did you know".
"beats": list of exactly 3 short sentences (max 12 words each) that build toward the answer, saving the biggest surprise for the last one. Do not repeat the hook.
"quiz_question": a question about a fact in the SOURCE, max 8 words
"quiz_options": list of 2 short answers, each max 12 characters, one correct
"quiz_answer": 0 or 1, index of the correct option
"reveal": one sentence (max 12 words) that states the correct answer
"key_phrases": list of 3-5 short phrases copied exactly from your beats to highlight
"footage_query": 2-4 words to search a film archive for footage of this subject
"punchline": a short funny reaction to the story, max 8 words, like a friend reacting. It must not state any new fact, number or name, e.g. "Marketing team: 1. Common sense: 0." or "Ken never stood a chance."
"emoji": one word for the reaction: skull, laugh, sob, mindblown, eyes, shock or sweat

SOURCE ({title}):
{text}'''

def hit_titles():
    # our best titles so far -> style examples for the model
    try:
        import stats
        w = stats.winners(3)
    except Exception: return ''
    if not w: return ''
    return ('\nTitles that got the most views on this channel (copy the style, not the facts): '
            + '; '.join(f'"{r["title"]}"' for r in w) + '\n')

def llm(title, text):
    r = requests.post(OLLAMA, json=dict(model=MODEL, prompt=PROMPT.format(title=title, text=text[:6000]).replace('\nSOURCE (', hit_titles() + '\nSOURCE (', 1),
                                        format='json', stream=False, options=dict(temperature=.6, num_ctx=8192)),
                      timeout=600)
    try: return json.loads(r.json()['response'])
    except (ValueError, KeyError): return {}

NUMW = dict(one=1, two=2, three=3, four=4, five=5, six=6, seven=7, eight=8, nine=9, ten=10, eleven=11, twelve=12,
            thirteen=13, fourteen=14, fifteen=15, sixteen=16, seventeen=17, eighteen=18, nineteen=19, twenty=20,
            thirty=30, forty=40, fifty=50, sixty=60, seventy=70, eighty=80, ninety=90, hundred=100)
HYPE = re.compile(r'!|\b(amazing|incredible|insane|shocking|mind.?blowing|unbelievable|crazy|epic|wild|jaw|you won.t believe|it.s true)\b', re.I)

def words2num(t):
    def f(m):
        a, b = m.group(1).lower(), (m.group(2) or '').lower()
        return str(NUMW[a] + (NUMW[b] if b else 0))
    keys = '|'.join(sorted(NUMW, key=len, reverse=True))
    return re.sub(rf'\b({keys})(?:-({keys}))?\b', f, t, flags=re.I)

def norm(t): return re.sub(r'\W+', ' ', t.lower()).strip()

STOP = set('the a an and or but of to in on at by for with from as is was were are be been it its this that these those '
           'he she they his her their them who which what when where how than then there into about after before over '
           'also only very just more most some many much one first'.split())

def cwords(t): return {w[:6] for w in norm(words2num(t)).split() if len(w) > 2 and w not in STOP}

def grounded(sent, src_sents):
    # share of a line's content words found in some 3-sentence window of the source
    cw = cwords(sent)
    if not cw: return True
    best = 0
    for i in range(len(src_sents)):
        win = cwords(' '.join(src_sents[i:i + 3]))
        best = max(best, len(cw & win) / len(cw))
    return best >= .4

def names_in(title, topic):
    # video title names the subject: every 3+ letter word of the topic (minus "(...)") shows up
    # or a why/how question title (mossbox style: "Why Britain's power grid fears half-time")
    ws = [w[:5] for w in re.findall(r'[a-z0-9]{4,}', re.sub(r'\(.*?\)', '', topic.lower())) if w not in STOP]
    tl = title.lower()
    if re.match(r'(why|how) ', tl) and len(tl.split()) >= 5: return True
    return any(w in tl for w in ws) if ws else True

def names_ok(sent, text):
    # capitalized words mid-sentence (names/places) must appear in source
    tl = text.lower()
    for w in re.findall(r'(?<![.!?]\s)(?<!^)\b([A-Z][a-z]{2,})\b', sent):
        b = re.sub(r"(['’]s|es|s)$", '', w.lower())
        if w.lower() not in tl and not re.search(r'\b' + re.escape(b), tl) and not re.search(r'\b' + re.escape(w.lower()[:5]), tl): return w
    return None

def tidy(s):
    # small model drifts from the shape -> coerce instead of reject
    for k in ('title', 'hook', 'reveal', 'quiz_question'):   # "!" alone shouldn't sink a script
        if isinstance(s.get(k), str): s[k] = re.sub(r'\.?!+', '.', s[k]).rstrip('.' if k == 'title' else '')
    if isinstance(s.get('beats'), list): s['beats'] = [re.sub(r'!+', '.', b) if isinstance(b, str) else b for b in s['beats']]
    if isinstance(s.get('beats'), str): s['beats'] = re.sub(r'!+', '.', s['beats'])
    if isinstance(s.get('beats'), str): s['beats'] = re.split(r'(?<=[.?])\s+', s['beats'])
    s['beats'] = [b for b in s.get('beats', []) if isinstance(b, str) and b.strip()][:3]
    o, a = s.get('quiz_options') or [], s.get('quiz_answer')
    if isinstance(a, str) and a in o: a = o.index(a)
    if isinstance(a, int) and len(o) > 2 and 0 <= a < len(o):
        other = next(x for i, x in enumerate(o) if i != a); o, a = ([o[a], other], 0) if a < 1 else ([other, o[a]], 1)
    s['quiz_options'], s['quiz_answer'] = [str(x) for x in o], a
    return s

VERIFY = '''You are a strict fact checker. For each numbered STATEMENT, answer true only if the SOURCE text clearly supports it. If the SOURCE does not say it, or says something different, answer false. Also answer false if the statement adds details the SOURCE does not state, such as a motive, secrecy, a joke, an accident, or words like first, only or never.
Return JSON: {{"results": [true or false for each statement, in order]}}

SOURCE:
{text}

STATEMENTS:
{stmts}'''

def verify(s, text):
    # 2nd pass: llm checks each claim against source at temp 0
    ans = s['quiz_options'][s['quiz_answer']]
    claims = [s['title'], s['hook'], *s['beats'], f"The answer to \"{s['quiz_question']}\" is: {ans}", s['reveal']]
    stmts = '\n'.join(f'{i + 1}. {c}' for i, c in enumerate(claims))
    r = requests.post(OLLAMA, json=dict(model=MODEL, prompt=VERIFY.format(text=text[:6000], stmts=stmts), format='json',
                                        stream=False, options=dict(temperature=0, num_ctx=8192)), timeout=600)
    try: res = json.loads(r.json()['response']).get('results', [])
    except (ValueError, KeyError, AttributeError): return 'verifier output unreadable'
    if len(res) < len(claims): return 'verifier incomplete'
    bad = [claims[i] for i, ok in enumerate(res[:len(claims)]) if ok is not True]
    return f'verifier rejected: {bad[0][:60]}' if bad else None

def check(s, text, topic=''):
    # -> error str or None. lines must be grounded in source; numbers + quiz answer must appear in it
    need = ['title', 'hook', 'beats', 'quiz_question', 'quiz_options', 'quiz_answer', 'reveal']
    if any(k not in s for k in need): return 'missing keys'
    s = tidy(s)
    if len(s['beats']) < 3 or len(s['quiz_options']) != 2 or s['quiz_answer'] not in (0, 1): return 'bad shape'
    allt = ' '.join([s['hook'], *s['beats'], s['quiz_question'], *s['quiz_options'], s['reveal']])
    tl = text.lower()
    for w in SPICY.findall(allt + ' ' + s['title']):   # attention words only if the source uses them
        stem = re.sub(r'(ly|ed|ing|s)$', '', w.lower())
        if not re.search(r'\b' + re.escape(stem) + r'(s|ed|ly|ing|ies)?\b', tl): return f'embellished: "{w}" not in source'
    if BLOCK.search(allt): return 'blocked word'
    if HYPE.search(allt + ' ' + s['title']): return 'hype wording'
    sents = re.split(r'(?<=[.!?])\s+', text)
    for ln in [s['hook'], *s['beats'], s['reveal']]:
        bad = names_ok(ln, text)
        if bad: return f'name not in source: {bad}'
        if not grounded(ln, sents): return f'not supported by source: {ln[:60]}'
    src = words2num(text).replace(',', '')
    for num in re.findall(r'\d[\d,.]*', words2num(allt)):
        num = num.rstrip('.,').replace(',', '')
        if num and num not in src: return f'number not in source: {num}'
    ans = s['quiz_options'][s['quiz_answer']]
    if not cwords(ans) <= cwords(text) and re.sub(r'\W', '', ans.lower()) not in re.sub(r'\W', '', text.lower()):
        return f'answer not in source: {ans}'
    if any(len(o) > 18 for o in s['quiz_options']): return 'option too long'
    if len(s['hook'].split()) > 16: return 'hook too long'
    if not re.search(r'\d', s['title']) and not names_in(s['title'], topic): return 'vague title (no number or name)'
    if sum(len(b.split()) for b in s['beats']) > 45 or len(s['reveal'].split()) > 18: return 'too long'
    # reveal must name the option marked correct
    rv, o = s['reveal'].lower(), [x.lower() for x in s['quiz_options']]
    a = s['quiz_answer']
    if o[1 - a] in rv and o[a] not in rv: return 'quiz answer contradicts reveal'
    return verify(s, text)

def mark(sent, phrases):
    for ph in phrases:
        if ph and ph in sent and '[' not in ph: sent = sent.replace(ph, f'[y:{ph}]', 1); break
    return re.sub(r'(?<![\w\[:])(\d[\d,.]*\d|\d)(?![\w\]])', lambda m: f'[r:{m.group(1)}]', sent)

# ---------- footage (free only)
def nasa_find(q):
    toks = [t for t in q.lower().split() if len(t) > 2]
    for mt in ('video', 'image'):
        try: items = requests.get(f'{media.NASA}/search', params=dict(q=q, media_type=mt), headers=UA, timeout=30).json()['collection']['items']
        except Exception: continue
        for it in items[:15]:
            d = it['data'][0]
            if sum(t in d['title'].lower() for t in toks) >= max(1, len(toks) - 1):
                return {'nasa': d['nasa_id'], 'size': 'medium' if mt == 'video' else 'large'}
    return None

FREE = re.compile(r'publicdomain|creativecommons\.org/licenses/by(-sa)?/', re.I)
def ia_find(q):
    for mt in ('movies', 'image'):
        try:
            docs = requests.get('https://archive.org/advancedsearch.php', headers=UA, timeout=30, params={
                'q': f'({q}) AND mediatype:{mt} AND (licenseurl:*publicdomain* OR licenseurl:*licenses/by*)',
                'fl[]': ['identifier', 'licenseurl', 'title'], 'rows': 10, 'output': 'json'}).json()['response']['docs']
        except Exception: continue
        for d in docs:
            lic = d.get('licenseurl', '')
            if not FREE.search(lic) or re.search(r'/by-(nc|nd)|/by-sa-nc', lic): continue
            try: files = requests.get(f"https://archive.org/metadata/{d['identifier']}", headers=UA, timeout=30).json()['files']
            except Exception: continue
            ext = ('.mp4',) if mt == 'movies' else ('.jpg', '.jpeg', '.png')
            ok = [f for f in files if f['name'].lower().endswith(ext) and 'thumb' not in f['name'].lower()
                  and 0 < int(f.get('size', 0)) < 150e6]
            if ok:
                f = min(ok, key=lambda f: int(f['size']))
                return {'ia': d['identifier'], 'file': f['name'], 'license': lic, 'artist': d.get('title', '')[:80]}
    return None

SKIP_IMG = re.compile(r'logo|icon|flag|map|symbol|signature|seal|coat.of.arms|commons-|wikiquote|wiktionary|edit-|'
                      r'question.book|ambox|portal|disambig|stub|padlock|crystal|nuvola|folder|speaker', re.I)

def article_images(title, lead=None, k=6):
    # free photos from the article: must live on commons (enwiki-only files = non-free, skipped)
    try: imgs = [i['title'] for pg in wiki(action='query', prop='images', titles=title, imlimit=60, redirects=1)['query']['pages'].values()
                 for i in pg.get('images', [])]
    except Exception: return []
    if lead: imgs.insert(0, 'File:' + requests.utils.unquote(lead.split('?')[0].split('/')[-1]).replace('_', ' '))
    imgs = [t for t in dict.fromkeys(imgs) if re.search(r'\.(jpe?g|png)$', t, re.I) and not SKIP_IMG.search(t)][:25]
    if not imgs: return []
    try:
        r = requests.get(media.API, params=dict(action='query', prop='imageinfo', iiprop='size|mime', titles='|'.join(imgs),
                                                format='json'), headers=UA, timeout=30).json()
        pages = r['query']['pages'].values()
    except Exception: return []
    ok = {p['title']: (3840 if p['imageinfo'][0]['width'] > p['imageinfo'][0]['height'] * 1.05 else 1920) for p in pages
          if 'imageinfo' in p and 'missing' not in p and p['imageinfo'][0]['width'] >= 700 and p['imageinfo'][0]['height'] >= 450}
    out, fails = [], 0
    for t in imgs:
        if t not in ok or len(out) >= k: continue
        if fails >= 2: print('  commons throttled, stop'); break
        try: path, _ = media.fetch(t, ok[t], tries=2); out.append(({'commons': t, 'width': ok[t]}, path)); fails = 0
        except BaseException as e: print('  img fail', t[:50], str(e)[:60]); fails += 1
    return out

CLIP_OK = re.compile(r'^(CC BY(-SA)? [0-9.]+|CC0|Public domain)', re.I)
def commons_clips(title, k=2):
    # free (cc/pd) commons videos whose file name names the subject
    ws = [w for w in re.findall(r'[a-z]{4,}', re.sub(r'\(.*?\)', '', title.lower())) if w not in STOP]
    if not ws: return []
    try:
        r = requests.get(media.API, params=dict(action='query', generator='search', gsrsearch=f'{title} filetype:video', gsrnamespace=6,
                         gsrlimit=20, prop='imageinfo', iiprop='size|extmetadata', format='json'), headers=UA, timeout=30).json()
    except Exception: return []
    out = []
    for p in (r.get('query') or {}).get('pages', {}).values():
        ii = (p.get('imageinfo') or [{}])[0]; lic = (ii.get('extmetadata', {}).get('LicenseShortName') or {}).get('value', '')
        if (CLIP_OK.match(lic) and (ii.get('duration') or 0) >= 6 and ii.get('height', 0) >= 720 and ii.get('size', 1e10) < 150e6
                and any(w in p['title'].lower() for w in ws)) and len(out) < k:
            try: path, _ = media.fetch(p['title'], None, tries=2); out.append(({'commons': p['title']}, path))
            except BaseException as e: print('  clip fail', p['title'][:50], str(e)[:60])
    return out

BROLL = {'tennis': [f'File:2018 Davis Cup Americas Zone - Uruguay vs Mexico - 0{i}.webm' for i in (1, 3, 5, 6, 7)]}
def broll(text, k=2):
    # generic free match footage for a sport, only when the subject has no clips of its own
    out = []
    for sport, files in BROLL.items():
        if sport not in text.lower(): continue
        for f in random.sample(files, len(files)):
            if len(out) >= k: break
            try: path, _ = media.fetch(f, None, tries=2); out.append(({'commons': f, 'broll': True}, path))
            except BaseException as e: print('  broll fail', f[-30:], str(e)[:60])
        break
    return out

def footage(title, q, lead, space=False, cat=''):
    # -> list of (src, path): a video clip if a free one exists, then article photos. card if nothing
    pool = commons_clips(title) if cat == 'sports' else []
    finds = [] if pool else ([lambda: nasa_find(q)] if space else []) + [lambda: ia_find(q), lambda: ia_find(title)]  # nasa only for space topics
    for find in finds:
        src = find()
        if src:
            try:
                path, meta = media.get(src)
                if Path(path).stat().st_size > 20000: pool.append((src, path)); break
            except BaseException as e: print('  footage fail', e)
    pool += article_images(title, lead, 6 - len(pool))
    if cat == 'sports' and not any(is_video(p) for _, p in pool): pool += broll(title + ' ' + (q or ''))
    return pool or [({'card': True}, None)]

def is_video(p): return p and p.lower().endswith(('.mp4', '.webm', '.ogv', '.mov'))

def dur(p):
    import subprocess
    from engine.voice import FF
    out = subprocess.run([FF, '-i', p], capture_output=True, text=True).stderr
    m = re.search(r'Duration: (\d+):(\d+):([\d.]+)', out)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0

# ---------- build topic json
EMOJI = dict(skull='1f480', laugh='1f602', sob='1f62d', mindblown='1f92f', eyes='1f440', shock='1f631', sweat='1f605')
YEAR = re.compile(r'^(1[0-9]{3}|20[0-9]{2})$')

def infographic(line):
    # line -> {'num':..} | {'bars':..} | {} from numbers in it
    plain = re.sub(r'\[\w:([^\]]+)\]', r'\1', line)
    def lab(rest):   # words right after the number, up to 2, stop at small words
        out = []
        for w in re.findall(r"[A-Za-z'’]+", rest)[:3]:
            if w.lower() in STOP or w.lower() in ('her', 'his', 'their', 'its'): break
            out.append(w)
        return ' '.join(out[:2])
    hits = []
    for m in re.finditer(r'(\$?\d[\d,.]*\d|\$?\d)(\s?(?:%|million|billion|thousand))?', plain):
        v = m.group(1).rstrip('.,'); hits.append((v + (m.group(2) or '').replace(' %', '%'), v, lab(plain[m.end():])))
    vals = [(full, l) for full, v, l in hits if not YEAR.match(v)]
    if len(vals) >= 2 and all(l for _, l in vals[:3]) and len({l.lower() for _, l in vals[:3]}) == len(vals[:3]):
        return {'bars': [list(x) for x in vals[:3]]}
    if vals: return {'num': {'v': vals[0][0], 'label': vals[0][1]}}
    yrs = [v for _, v, _ in hits if YEAR.match(v)]
    return {'num': {'v': yrs[0], 'label': 'REWIND'}} if yrs else {}

def punch_ok(s, text):
    p = str(s.get('punchline') or '').strip()
    if not p or len(p.split()) > 10 or re.search(r'\d', p) or BLOCK.search(p) or BAD_TITLE.search(p) or HYPE.search(p): return None
    if names_ok(p, text): return None
    return p

def bold_spec(T, s, text, lines, mk, style):
    # full-bleed spec: big words + infographics + reaction emoji (explain) / music cut edit (sports)
    ph = s.get('key_phrases', [])
    beats, seen_year = [], False
    for i, ln in enumerate(lines):
        b = {'text': mark(ln, ph), 'media': mk(i)}
        g = infographic(ln) if style == 'explain' else {}
        if g.get('num') and YEAR.match(g['num']['v']):
            if seen_year: g = {}
            seen_year = True
        b.update(g); beats.append(b)
    p = punch_ok(s, text)
    if p: beats.append({'text': p, 'media': mk(len(lines)), 'emoji': EMOJI.get(str(s.get('emoji', '')).lower().strip(), '1f480')})
    beats.append({'text': 'Follow for more [y:%s].' % ('sports history' if style == 'edit' else 'stories like this'), 'media': mk(len(lines) + 1)})
    T.update(renderer='bold', style=style, beats=beats)
    return T

def build(title, text, s, pool, cat='', style='classic'):
    slug = re.sub(r'\W+', '-', title.lower()).strip('-')[:40]
    lines = [s['hook'], *s['beats'][:3]]
    years = [int(y) for y in re.findall(r'\b(1[0-9]{3}|20[0-2][0-9])\b', ' '.join(lines + [s['reveal']]))]
    yr = years[0] if years else None
    # beat i -> pool[i % len]; video clips get spread start points
    mkeys = [f'm{j}' for j in range(len(pool))]
    starts = [0] * 6
    vids = [p for _, p in pool if is_video(p)]
    if vids:
        L = dur(vids[0]); a, b = L * .08, max(L * .85 - 6, L * .08 + 1)
        starts = [round(a + (b - a) * i / 5, 1) for i in range(6)]
    mk = lambda i: mkeys[i % len(mkeys)]
    kbs = [[[.5, .5, 1], [.45, .45, 1.25]], [[.4, .5, 1.3], [.6, .5, 1.3]], [[.5, .4, 1.5], [.5, .55, 1.15]],
           [[.6, .5, 1.1], [.4, .45, 1.35]], [[.5, .5, 1.6], [.5, .5, 1.9]], [[.5, .5, 1.9], [.5, .5, 1.2]]]
    ph = s.get('key_phrases', [])
    beats = []
    for i, ln in enumerate(lines):
        ys = re.findall(r'\b(1[0-9]{3}|20[0-2][0-9])\b', ln); yr = int(ys[0]) if ys else yr
        b = {'text': mark(ln, ph), 'media': mk(i), 'media_opts': {'start': starts[i], 'kb': kbs[i]}}
        if yr: b['year'] = yr
        if i == 0 and yr: b['stamp'] = str(yr)
        beats.append(b)
    q = {'options': [o.upper() for o in s['quiz_options']], 'answer': s['quiz_answer']}
    beats.append({'text': 'Quick guess: ' + s['quiz_question'], 'media': mk(4), 'overlay': 'quiz', 'quiz': q,
                  'countdown': 3, 'media_opts': {'start': starts[4], 'kb': kbs[4]}, **({'year': yr} if yr else {})})
    ans = s['quiz_options'][s['quiz_answer']]
    rv = s['reveal'] if ans.lower() in s['reveal'].lower() else f'{ans}. {s["reveal"]}'
    beats.append({'text': mark(rv, [ans]).replace(f'[y:{ans}]', f'[g:{ans}]', 1), 'media': mk(5), 'overlay': 'quiz', 'quiz': q,
                  'reveal': True, 'media_opts': {'start': starts[5], 'kb': kbs[5]}, **({'year': yr} if yr else {})})
    media_d = {k: dict(src) for k, (src, _) in zip(mkeys, pool)}
    T = {'title': s['title'][:90] + ' #shorts', 'description': ' '.join(s['beats'][:3]) + '\n\n' + TAGS.get(cat, '#history #facts'), 'channel': CH,
         'voice': 'en-US-AndrewMultilingualNeural', 'rate': '+20%', 'auto': True, 'category': cat, 'music': 'library',
         'footer': 'Source: Wikipedia', 'media': media_d, 'beats': beats, 'music_track': random.choice(MYSTERY),
         'sources': [f"{title} — Wikipedia: https://en.wikipedia.org/wiki/{title.replace(' ', '_')}"]}
    real = sum(1 for src, _ in pool if not src.get('card'))
    if cat == 'sports' and real >= 3:
        # sports edit: clips + photos cut on the music, speed ramps, name tag
        from engine import music
        T.update(music_track=random.choice(music.EDIT_TRACKS), rate='+22%')
        nm = re.sub(r'\s*\(.*?\)', '', title)
        if len(nm) <= 22 and not any(src.get('broll') for src, _ in pool): T['tag'] = nm   # no name tag over other players
        bold_spec(T, s, text, lines, mk, 'edit')
    elif style == 'explain' and real >= 2:
        T['rate'] = '+24%'
        bold_spec(T, s, text, lines, mk, 'explain')
    p = ROOT / 'topics' / 'auto' / f'{slug}.json'; p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(T, indent=2, ensure_ascii=False), encoding='utf-8')
    return p

def make(title, cat='', style='classic'):
    title, text, lead = article(title)
    if len(text) < 800: return print('  skip: short article')
    if BLOCK.search(text[:2500]): return print('  skip: blocked topic')
    for attempt in range(4):
        try: s = llm(title, text)
        except Exception as e: print('  llm error', e); continue
        err = check(s, text, title)
        if not err: break
        print(f'  reject ({err})')
    else: return None
    space = len(re.findall(r'NASA|astronaut|spacecraft|orbit|rocket|Apollo|satellite', text)) >= 3
    pool = footage(title, s.get('footage_query') or title, lead, space, cat)
    try: requests.post(OLLAMA, json=dict(model=MODEL, keep_alive=0), timeout=30)  # free ram before render
    except Exception: pass
    p = build(title, text, s, pool, cat, style)
    print('  script ok ->', p.name, '| footage:', ', '.join(next(iter(x)) for x, _ in pool))
    try: return render(str(p))
    except BaseException:
        for f in (ROOT / 'out').glob(p.stem + '.*'): f.unlink(missing_ok=True)  # drop partial files
        raise

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('-n', type=int, default=1); ap.add_argument('-t')
    a = ap.parse_args()
    todo = [a.t] if a.t else pick(a.n)
    made = 0
    for t in todo:
        if made >= a.n: break
        print('->', t)
        try: out = make(t)
        except Exception: traceback.print_exc(); out = None
        DONE.open('a', encoding='utf-8').write(t + '\n')
        if out: made += 1; print('  rendered', out)
    if made:
        import publish; publish.enqueue()
    print(f'made {made}')
