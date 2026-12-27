# ~50s "history memes that are actually true" compilation. 8 memes, each = free article photo + caption
# joke must sit on a real fact from the article; fact gets the same checks + verifier as normal shorts
#   python meme.py         make one -> out/
import json, random, re, time, requests
from pathlib import Path
import auto
from engine.render import render

ROOT = Path(__file__).resolve().parent
DONE = ROOT / 'topics' / 'meme_done.txt'
LAST = ROOT / 'topics' / 'meme_last.txt'
EVERY_H = 8           # 3x a day
N_MEMES = 8
UPBEAT = ['Monkeys Spinning Monkeys', 'Fluffing a Duck', 'Sneaky Snitch', 'Pixel Peeker Polka - faster', 'Hep Cats']

PROMPT = '''You write one caption for a funny, family-friendly history meme. The joke must be based on a real fact from the SOURCE.
Keep it clean and kind: no insults, no politics, no religion, no violence, nothing about death, injury, illness, drugs, alcohol or sex.
Use one of these formats:
"POV: you are ..."
"Nobody: ... {{subject}}: ..."
"Me: ... Also me: ..."
"When you ..."
"{{subject}} be like: ..."
"Me explaining to my friends that ..."

Return JSON with these keys:
"caption": the meme caption, max 18 words, no emojis, no hashtags
"fact": the real fact from the SOURCE that the joke is based on, one plain sentence, max 20 words

SOURCE ({title}):
{text}'''

MEME_WORDS = {'Pov', 'Nobody', 'Also', 'Me', 'When', 'Like'}
TITLES = ['History memes that are actually true', 'True history, but make it memes', 'Real history facts as memes',
          'History memes you can fact check']

def due():
    try: return time.time() - float(LAST.read_text().strip()) >= EVERY_H * 3600
    except Exception: return True

def mark_made(): LAST.write_text(str(int(time.time())))

def one(title):
    # -> dict(caption, fact, title, src, path) or None
    title, text, lead = auto.article(title)
    if len(text) < 800 or auto.BLOCK.search(text[:2500]): return None
    try:
        r = requests.post(auto.OLLAMA, json=dict(model=auto.MODEL, prompt=PROMPT.format(title=title, text=text[:5000]),
                                                 format='json', stream=False, options=dict(temperature=.8, num_ctx=8192)), timeout=600)
        s = json.loads(r.json()['response'])
    except Exception as e: return print('  llm error', str(e)[:60])
    cap, fact = str(s.get('caption', '')).strip(), str(s.get('fact', '')).strip()
    if not cap or not fact: return print('  missing caption/fact')
    both = cap + ' ' + fact
    if auto.BLOCK.search(both) or auto.BAD_TITLE.search(both): return print('  blocked word')
    if len(cap.split()) > 20 or len(fact.split()) > 24: return print('  too long')
    if '#' in cap: return print('  hashtag')
    sents = re.split(r'(?<=[.!?])\s+', text)
    if not auto.grounded(fact, sents): return print('  fact not in source')
    capn = ' '.join(w for w in re.split(r'\s+', cap) if w.strip(':.,').capitalize() not in MEME_WORDS)
    for ln in (fact, capn):
        bad = auto.names_ok(ln, text)
        if bad: return print('  name not in source:', bad)
    src = auto.words2num(text).replace(',', '')
    for num in re.findall(r'\d[\d,.]*', auto.words2num(both)):
        num = num.rstrip('.,').replace(',', '')
        if num and num not in src: return print('  number not in source:', num)
    try:
        v = requests.post(auto.OLLAMA, json=dict(model=auto.MODEL, prompt=auto.VERIFY.format(text=text[:6000], stmts=f'1. {fact}'),
                                                 format='json', stream=False, options=dict(temperature=0, num_ctx=8192)), timeout=600)
        if json.loads(v.json()['response']).get('results', [False])[0] is not True: return print('  verifier rejected fact')
    except Exception: return print('  verifier unreadable')
    imgs = auto.article_images(title, lead, 1)
    if not imgs: return print('  no free photo')
    (src_d, path), = imgs
    return dict(caption=cap, fact=fact, title=title, src=src_d, path=path)

def topics(k=60):
    # popular seed topics across categories, best categories (by our views) weighted up
    import stats
    done = set(DONE.read_text(encoding='utf-8').splitlines()) if DONE.exists() else set()
    cats = auto.seeds()
    w = stats.cat_weights(list(cats))
    pool = [(t, c) for c, ts in cats.items() for t in ts if t not in done]
    pool = random.sample(pool, min(k, len(pool)))   # pageview lookups are slow, sample first
    v = auto.views([t for t, _ in pool])
    return [t for t, c in sorted(pool, key=lambda x: -(v[x[0]] + 1) * w.get(x[1], 1) * random.uniform(.3, 1.7))]

def make(max_tries=16):
    got = []
    for t in topics()[:max_tries]:
        if len(got) >= N_MEMES: break
        print('  meme ->', t, flush=True)
        try: m = one(t)
        except Exception as e: print('  fail', str(e)[:80]); m = None
        with DONE.open('a', encoding='utf-8') as f: f.write(t + '\n')
        if m: got.append(m); print('    ok:', m['caption'])
        time.sleep(2)   # go easy on wikimedia
    if len(got) < 6: return print(f'  only {len(got)} memes, skip')
    try: requests.post(auto.OLLAMA, json=dict(model=auto.MODEL, keep_alive=0), timeout=30)
    except Exception: pass
    stamp = time.strftime('%Y%m%d-%H%M')
    media = {f'm{i}': dict(m['src']) for i, m in enumerate(got)}
    kb = [[[.5, .5, 1], [.5, .5, 1.2]], [[.45, .5, 1.2], [.55, .5, 1.2]]]
    beats = [{'text': 'History memes, but every one is [y:actually true].', 'media': 'm0', 'hook': True,
              'media_opts': {'kb': kb[0]}}]
    for i, m in enumerate(got):
        beats.append({'text': m['caption'], 'media': f'm{i}', 'media_opts': {'kb': kb[i % 2]}})
    beats.append({'text': 'Which one got you? [y:Follow] for more.', 'media': f'm{len(got) - 1}', 'media_opts': {'kb': kb[1]}})
    beats = [{**b, 'top': b['text']} if 0 < i < len(beats) - 1 else b for i, b in enumerate(beats)]   # meme cards
    T = {'title': random.choice(TITLES) + ' #shorts', 'channel': auto.CH, 'voice': 'en-US-AndrewMultilingualNeural',
         'renderer': 'bold', 'style': 'memes', 'rate': '+15%', 'auto': True, 'category': 'memes', 'music': 'library', 'music_track': random.choice(UPBEAT),
         'footer': 'Facts: Wikipedia', 'media': media, 'beats': beats,
         'description': 'The real facts behind each meme:\n' + '\n'.join(f'{i + 1}. {m["fact"]}' for i, m in enumerate(got)),
         'sources': [f"{m['title']} — Wikipedia: https://en.wikipedia.org/wiki/{m['title'].replace(' ', '_')}" for m in got]}
    p = ROOT / 'topics' / 'auto' / f'memes-{stamp}.json'; p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(T, indent=2, ensure_ascii=False), encoding='utf-8')
    print('  memes script ->', p.name)
    try: return render(str(p))
    except BaseException:
        for f in (ROOT / 'out').glob(p.stem + '.*'): f.unlink(missing_ok=True)
        raise

BANK = ROOT / 'topics' / 'meme_bank.json'   # hand-written jokes, each on a real wiki fact

def bank_check(b, title, text):
    # -> reason or None. written jokes still get the fact checks
    allt = ' '.join([b['top'], b['punch'], b['fact']])
    if auto.BLOCK.search(text[:2500]) or auto.BLOCK.search(allt) or auto.BAD_TITLE.search(allt): return 'blocked word'
    sents = re.split(r'(?<=[.!?])\s+', text)
    if not auto.grounded(b['fact'], sents): return 'fact not in source'
    for ln in (b['fact'], b['top']):
        ln = ' '.join(w for w in re.split(r'\s+', ln) if w.strip(':.,?!').capitalize() not in MEME_WORDS)
        bad = auto.names_ok(ln, text)
        if bad: return f'name not in source: {bad}'
    src = auto.words2num(text).replace(',', '')
    for num in re.findall(r'\d[\d,.]*', auto.words2num(allt)):
        num = num.rstrip('.,').replace(',', '')
        if num and num not in src: return f'number not in source: {num}'
    return None

def verify(fact, text):
    try:
        v = requests.post(auto.OLLAMA, json=dict(model=auto.MODEL, prompt=auto.VERIFY.format(text=text[:6000], stmts=f'1. {fact}'),
                                                 format='json', stream=False, options=dict(temperature=0, num_ctx=8192)), timeout=600)
        return json.loads(v.json()['response']).get('results', [False])[0] is True
    except Exception: return False

def bank_next():
    # next unused bank joke that passes checks + has a free photo
    done = set(DONE.read_text(encoding='utf-8').splitlines()) if DONE.exists() else set()
    bank = [b for b in json.loads(BANK.read_text(encoding='utf-8')) if 'bank:' + b['article'] not in done]
    random.shuffle(bank)
    for b in bank:
        with DONE.open('a', encoding='utf-8') as f: f.write('bank:' + b['article'] + '\n')
        print('  bank meme ->', b['article'], flush=True)
        try: title, text, lead = auto.article(b['article'])
        except Exception as e: print('  fetch fail', str(e)[:60]); continue
        why = bank_check(b, title, text)
        if why: print('  skip:', why); continue
        if not verify(b['fact'], text): print('  skip: verifier'); continue
        imgs = auto.article_images(title, lead, 1)
        if not imgs: print('  skip: no free photo'); continue
        (src, path), = imgs
        return {**b, 'title': title, 'src': src}
    print('  meme bank empty'); return None

def make_quick():
    # one-joke short, ~8s, loops: setup card on top, full-width photo, boom + zoom + punchline + emoji
    m = bank_next()
    if not m: return None
    try: requests.post(auto.OLLAMA, json=dict(model=auto.MODEL, keep_alive=0), timeout=30)
    except Exception: pass
    top, pun = m['top'].strip(), m['punch'].strip()
    print('    ok:', top, '/', pun)
    h1 = min(4.0, max(2.0, .26 * len(top.split())))
    beats = [{'text': top, 'top': top, 'media': 'm0', 'hold': h1},
             {'text': top, 'top': top, 'media': 'm0', 'hold': 3.4 + .2 * len(pun.split()), 'punch': True, 'ptext': pun,
              'stamp': 'TRUE STORY', 'emoji': m.get('emoji') or '1f480'}]
    T = {'title': re.sub(r'[.!,;:]+$', '', top)[:95] + ' #shorts', 'channel': auto.CH, 'renderer': 'bold', 'style': 'quick',
         'auto': True, 'category': 'memes', 'music': 'library', 'music_track': random.choice(UPBEAT), 'footer': 'Facts: Wikipedia',
         'media': {'m0': dict(m['src'])}, 'beats': beats,
         'description': f"True story: {m['fact']}\n\n#memes #history #funny",
         'sources': [f"{m['title']} — Wikipedia: https://en.wikipedia.org/wiki/{m['title'].replace(' ', '_')}"]}
    p = ROOT / 'topics' / 'auto' / f"quickmeme-{time.strftime('%Y%m%d-%H%M')}.json"; p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(T, indent=2, ensure_ascii=False), encoding='utf-8')
    print('  quick meme script ->', p.name)
    try: return render(str(p))
    except BaseException:
        for f in (ROOT / 'out').glob(p.stem + '.*'): f.unlink(missing_ok=True)
        raise

def collect(n, max_tries):
    got = []
    for t in topics(max_tries)[:max_tries]:
        if len(got) >= n: break
        print('  meme ->', t, flush=True)
        try: m = one(t)
        except Exception as e: print('  fail', str(e)[:80]); m = None
        with DONE.open('a', encoding='utf-8') as f: f.write(t + chr(10))
        if m: got.append(m); print('    ok:', m['caption'])
        time.sleep(2)
    return got

def make_long(n=30, max_tries=75, min_ok=18):
    # 16:9 compilation, ~4-6 min. rounds of 10, each meme read out
    from engine.longform import render_long
    got = collect(n, max_tries)
    if len(got) < min_ok: return print(f'  only {len(got)} memes, skip long comp')
    try: requests.post(auto.OLLAMA, json=dict(model=auto.MODEL, keep_alive=0), timeout=30)
    except Exception: pass
    stamp = time.strftime('%Y%m%d')
    vol = len(list((ROOT / 'topics' / 'auto').glob('longmemes-*.json'))) + 1
    segs = [{'type': 'card', 'text': f'{len(got)} history memes', 'sub': 'EVERY ONE IS TRUE',
             'say': f'{len(got)} history memes, and every single one is based on a real fact.'}]
    for i, m in enumerate(got):
        if i % 10 == 0 and i: segs.append({'type': 'card', 'text': f'Round {i // 10 + 1}', 'sub': 'KEEP GOING'})
        segs.append({'type': 'meme', 'text': m['caption'], 'media': f'm{i}'})
    segs.append({'type': 'card', 'text': 'Which one got you?', 'sub': 'PAST TENSE', 'say': 'Which one got you? Tell me in the comments, and subscribe for more.'})
    T = {'title': f'{len(got)} History Memes That Are Actually True (Vol. {vol})', 'kind': 'memes', 'category': 'memes',
         'thumb': f'{len(got)} TRUE HISTORY MEMES', 'voice': 'en-US-AndrewMultilingualNeural', 'rate': '+10%',
         'music_track': random.choice(UPBEAT), 'media': {f'm{i}': dict(m['src']) for i, m in enumerate(got)}, 'segs': segs,
         'description': 'The real fact behind each meme:' + chr(10) + chr(10).join(f'{i + 1}. {m["fact"]}' for i, m in enumerate(got)) + chr(10) * 2 + '#memes #history #historymemes',
         'sources': [f"{m['title']} — Wikipedia: https://en.wikipedia.org/wiki/{m['title'].replace(' ', '_')}" for m in got]}
    p = ROOT / 'topics' / 'auto' / f'longmemes-{stamp}.json'; p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(T, indent=1, ensure_ascii=False), encoding='utf-8')
    print('  long memes ->', p.name, flush=True)
    try: return render_long(str(p))
    except BaseException:
        for f in (ROOT / 'out').glob(p.stem + '.*'): f.unlink(missing_ok=True)
        raise

if __name__ == '__main__':
    import sys
    print(make_long() if sys.argv[1:] == ['long'] else make())
