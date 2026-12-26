# long-form history show: one topic, ~6-8 chapters from the article's sections, ~6-9 min, 16:9
# every line checked like shorts (grounded, names, numbers, no embellishment) + verifier per chapter; bad lines dropped
#   python show.py [-t "Topic"]
import json, random, re, time, argparse, requests
from pathlib import Path
import auto
from engine.longform import render_long

ROOT = Path(__file__).resolve().parent
DONE = ROOT / 'topics' / 'show_done.txt'
CATS = ['internet', 'gaming', 'sports', 'famous events', 'pop culture', 'history']
SKIP_SEC = re.compile(r'see also|references|notes|external|further|bibliography|sources|gallery|legacy in|in popular culture|'
                      r'death|controvers|lawsuit|legal|crime|criticism|reception|sales|personnel|track listing|cast|filmography', re.I)

CHAPTER = '''You write narration for one chapter of a history explainer video on YouTube. Use ONLY facts stated in the SOURCE. Do not add any fact, number, name or date that is not in the SOURCE.
Plain wording, like explaining something surprising to a curious friend. No hype words. No questions to the viewer.
Return JSON with these keys:
"heading": chapter title, max 6 words
"lines": list of 6 to 9 sentences that tell this part of the story in order, each max 22 words

TOPIC: {topic}
SOURCE ({section}):
{text}'''

INTRO = '''You write the opening of a history explainer video on YouTube. Use ONLY facts stated in the SOURCE.
Return JSON with these keys:
"title": video title under 70 characters. State the most surprising fact plainly, with a specific number or name from the SOURCE. No emojis, no hype words.
"thumb": 2 to 4 words for the thumbnail, from the SOURCE
"hook": one sentence, max 20 words: the most surprising fact in the SOURCE, to open the video
"lines": list of 3 to 5 sentences that set up the story, each max 22 words

SOURCE ({topic}):
{text}'''

def gen(prompt):
    try:
        r = requests.post(auto.OLLAMA, json=dict(model=auto.MODEL, prompt=prompt, format='json', stream=False,
                                                 options=dict(temperature=.5, num_ctx=8192)), timeout=900)
        return json.loads(r.json()['response'])
    except Exception as e: print('   llm error', str(e)[:60]); return {}

def ok_line(ln, text, sents):
    if not isinstance(ln, str) or not ln.strip(): return False
    if len(ln.split()) > 26 or auto.HYPE.search(ln) or auto.BLOCK.search(ln) or auto.BAD_TITLE.search(ln): return False
    tl = text.lower()
    for w in auto.SPICY.findall(ln):
        stem = re.sub(r'(ly|ed|ing|s)$', '', w.lower())
        if not re.search(r'\b' + re.escape(stem) + r'(s|ed|ly|ing|ies)?\b', tl): return False
    if auto.names_ok(ln, text) or not auto.grounded(ln, sents): return False
    src = auto.words2num(text).replace(',', '')
    for num in re.findall(r'\d[\d,.]*', auto.words2num(ln)):
        num = num.rstrip('.,').replace(',', '')
        if num and num not in src: return False
    return True

def verify(lines, text):
    # -> lines the verifier accepts
    if not lines: return []
    stmts = '\n'.join(f'{i + 1}. {c}' for i, c in enumerate(lines))
    try:
        r = requests.post(auto.OLLAMA, json=dict(model=auto.MODEL, prompt=auto.VERIFY.format(text=text[:6000], stmts=stmts), format='json',
                                                 stream=False, options=dict(temperature=0, num_ctx=8192)), timeout=900)
        res = json.loads(r.json()['response']).get('results', [])
    except Exception: return []
    return [c for c, ok in zip(lines, res) if ok is True]

def sections(topic):
    j = auto.wiki(action='query', prop='extracts|pageimages', explaintext=1, titles=topic, redirects=1, piprop='original')
    pg = next(iter(j['query']['pages'].values()))
    full = pg.get('extract', ''); title = pg.get('title', topic)
    parts = re.split(r'\n(==+)\s*([^=\n]+?)\s*==+\n', '\n' + full)
    lead, secs, top = parts[0].strip(), [], ''
    for i in range(1, len(parts) - 2, 3):
        lvl, name, body = len(parts[i]), parts[i + 1].strip(), parts[i + 2].strip()
        if lvl == 2: top = name
        if SKIP_SEC.search(name) or SKIP_SEC.search(top) or auto.BLOCK.search(body[:3000]): continue
        if len(body) < 600:
            if secs and len(body) > 150 and lvl > 2: secs[-1] = (secs[-1][0], (secs[-1][1] + '\n' + body)[:4500])
            continue
        secs.append((name, body[:4500]))
    return title, lead, secs, (pg.get('original') or {}).get('source')

def pick():
    done = set(DONE.read_text(encoding='utf-8').splitlines()) if DONE.exists() else set()
    import stats
    cats = auto.seeds(); w = stats.cat_weights(CATS)
    pool = [(t, c) for c in CATS for t in cats.get(c, []) if t not in done]
    for r in stats.winners(3): pool += [(t, r['cat']) for t in stats.related(r['topic'])[:5] if t not in done]
    pool = random.sample(pool, min(40, len(pool)))
    v = auto.views([t for t, _ in pool])
    return sorted(pool, key=lambda x: -(v[x[0]] + 1) * w.get(x[1], 1) * random.uniform(.5, 1.5))

def make(topic=None):
    for t, cat in ([(topic, '')] if topic else pick()[:10]):
        print(' show ->', t, flush=True)
        with DONE.open('a', encoding='utf-8') as f: f.write(t + '\n')
        try: title, lead, secs, lead_img = sections(t)
        except Exception as e: print('   wiki fail', str(e)[:60]); continue
        if len(secs) < 4 or len(lead) < 400: print('   too thin'); continue
        imgs = auto.article_images(title, lead_img, 14)
        if len(imgs) < 3: print(f'   only {len(imgs)} free photos'); continue
        # intro
        full = lead + '\n' + '\n'.join(b for _, b in secs)
        it = gen(INTRO.format(topic=title, text=lead[:5000]))
        lsents = re.split(r'(?<=[.!?])\s+', lead)
        hook = it.get('hook', '')
        ttl = str(it.get('title', ''))
        if not ttl or auto.HYPE.search(ttl) or auto.BAD_TITLE.search(ttl) or len(ttl) > 90: ttl = f'The Story of {title}'
        cand = ([hook] if ok_line(hook, lead, lsents) else []) + [l for l in it.get('lines', []) if ok_line(l, lead, lsents)][:5]
        intro = verify(cand + [ttl], lead)
        if ttl not in intro: ttl = f'The Story of {title}'
        intro = [l for l in intro if l != ttl]
        if len(intro) < 2: print(f'   intro failed checks ({len(intro)} lines)'); continue
        chapters = []
        for name, body in secs[:9]:
            if len(chapters) >= 7: break
            c = gen(CHAPTER.format(topic=title, section=name, text=body))
            sents = re.split(r'(?<=[.!?])\s+', body)
            good = verify([l for l in c.get('lines', []) if ok_line(l, body, sents)], body)
            print(f'   chapter "{name}": {len(good)} lines ok')
            if len(good) >= 4:
                hd = str(c.get('heading') or name)
                if auto.BAD_TITLE.search(hd) or len(hd.split()) > 8: hd = name
                chapters.append((hd, good))
        if len(chapters) < 4: print('   not enough chapters'); continue
        return build(title, cat, ttl, it.get('thumb') or title, intro, chapters, imgs)
    return None

def build(title, cat, ttl, thumb, intro, chapters, imgs):
    try: requests.post(auto.OLLAMA, json=dict(model=auto.MODEL, keep_alive=0), timeout=30)
    except Exception: pass
    media = {f'm{i}': dict(src) for i, (src, _) in enumerate(imgs)}
    kbs = [[[.5, .5, 1.0], [.5, .45, 1.15]], [[.4, .5, 1.2], [.6, .5, 1.2]], [[.5, .55, 1.3], [.5, .45, 1.1]], [[.6, .5, 1.1], [.4, .5, 1.25]]]
    segs, k = [], 0
    def line(text, chap):
        nonlocal k
        segs.append({'type': 'line', 'text': text, 'media': f'm{(k // 2) % len(imgs)}', 'kb': kbs[k % 4], 'chapter': chap}); k += 1
    for l in intro: line(l, '')
    segs.append({'type': 'card', 'text': title, 'sub': 'PAST TENSE', 'say': f"This is the story of {title}."})
    for i, (hd, ls) in enumerate(chapters):
        segs.append({'type': 'card', 'text': hd, 'sub': f'PART {i + 1}'})
        k = (k // 2 + 1) * 2   # new photo each chapter
        for l in ls: line(l, hd)
    segs.append({'type': 'card', 'text': 'Thanks for watching', 'sub': 'PAST TENSE', 'say': f'That was the story of {title}. Subscribe for more stories like this.'})
    slug = 'show-' + re.sub(r'\W+', '-', title.lower()).strip('-')[:40]
    T = {'title': ttl[:95], 'kind': 'show', 'category': cat, 'thumb': thumb, 'voice': 'en-US-AndrewMultilingualNeural', 'rate': '+5%',
         'music_track': random.choice(['Investigations', 'Cipher', 'Wallpaper', 'Carefree']), 'media': media, 'segs': segs,
         'description': f'The story of {title}, in {len(chapters)} parts.\n\n' + '\n'.join(f'Part {i + 1}: {hd}' for i, (hd, _) in enumerate(chapters))
                        + '\n\nEvery fact in this video comes from the Wikipedia article below.\n\n#history #documentary #explained',
         'sources': [f"{title} — Wikipedia: https://en.wikipedia.org/wiki/{title.replace(' ', '_')}"]}
    p = ROOT / 'topics' / 'auto' / f'{slug}.json'; p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(T, indent=1, ensure_ascii=False), encoding='utf-8')
    print('  show script ->', p.name, f'({sum(len(l) for _, l in chapters) + len(intro)} lines)', flush=True)
    try: return render_long(str(p))
    except BaseException:
        for f in (ROOT / 'out').glob(p.stem + '.*'): f.unlink(missing_ok=True)
        raise

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('-t'); a = ap.parse_args()
    print(make(a.t))
