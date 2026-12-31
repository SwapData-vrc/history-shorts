# gh actions entry: refresh view stats, then one job per run:
#   history show episode (2x/month) > long meme comp (weekly) > short (DAILY/day, spaced)
import os, sys, time, json, traceback, datetime as dt
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEC = ROOT / 'secrets'; SEC.mkdir(exist_ok=True)
for env, fn in (('YT_CLIENT_SECRET', 'client_secret.json'), ('YT_TOKEN', 'token.json')):
    v = os.environ.get(env, '').strip()
    if v: (SEC / fn).write_text(v, encoding='utf-8')

import auto, publish, stats

MAX_TOPICS = 10
QUOTA = ROOT / 'topics' / 'quota_hit.txt'
LONG = ROOT / 'topics' / 'long_last.json'
LONG_EVERY_D = {'show': 15, 'longmemes': 7}     # show 2x/month, memes weekly
LONG_KINDS = ('show', 'longmemes')
# fixed daily posting times (eastern) = consistency. odd slots are sports edits
SLOTS_ET = [6, 9, 12, 15, 18, 21]          # 6/day = yt quota (1600 units/upload, 10k/day)
SLOT_KIND = {0: 'memes', 1: 'edit', 2: 'city', 3: 'sports', 4: 'edit', 5: 'edit'}   # 2026-12-31 user: no history/pop why-videos; memes, marvel edits (home pc), city, sports
POP_SHARE = .6       # pop culture gets the views -> most explain slots
QUICK_SHARE = 1.0    # meme slot: written one-joke 8s shorts only. llm-written comps were unfunny (2026-12-27)
MAX_UPLOADS_PT_DAY = 6
EARLY_MIN = 20       # start making the video this long before the slot
MODE = os.environ.get('MODE', 'auto').strip() or 'auto'   # auto | sports | short | memes | city | city:<name> | topic:<wiki title> | show | longmemes
DRY = os.environ.get('DRY', '').strip() == '1'                # render only, keep mp4 in out/
JOB = os.environ.get('JOB', 'short')                       # short (shorts.yml) | long (long.yml)

def quota_blocked():
    # yt upload quota resets at midnight pacific
    try: hit = float(QUOTA.read_text().strip())
    except Exception: return False
    from zoneinfo import ZoneInfo
    pt = dt.datetime.now(ZoneInfo('America/Los_Angeles'))
    return hit >= pt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

def long_last():
    try: return json.loads(LONG.read_text())
    except Exception: return {}

def long_due():
    # -> kind or None. never 2 long uploads within 2 days
    last = long_last(); now = time.time()
    if last and now - max(last.values()) < 2 * 86400: return None
    for k in LONG_KINDS:
        if now - last.get(k, 0) >= LONG_EVERY_D[k] * 86400: return k
    return None

def mark_long(k, ok=True):
    # ok -> next in LONG_EVERY_D days. fail -> retry in ~1 day
    d = long_last(); d[k] = int(time.time() - (0 if ok else (LONG_EVERY_D[k] - 1) * 86400)); LONG.write_text(json.dumps(d))

def _slots():
    # slot datetimes yesterday..tomorrow, eastern
    from zoneinfo import ZoneInfo
    now = dt.datetime.now(ZoneInfo('America/New_York'))
    out = []
    for dd in (-1, 0, 1):
        day = (now + dt.timedelta(days=dd)).replace(minute=0, second=0, microsecond=0)
        out += [(day.replace(hour=h), i) for i, h in enumerate(SLOTS_ET)]
    return now, out

def next_slot_min():
    now, sl = _slots()
    return min((s - now).total_seconds() / 60 for s, _ in sl if s > now)

def short_slot():
    # -> (open, why, kind). latest slot (counting EARLY_MIN lead) with no short posted since 1h before it
    now, sl = _slots()
    due = [(s, i) for s, i in sl if s - dt.timedelta(minutes=EARLY_MIN) <= now]
    s, i = max(due)
    from zoneinfo import ZoneInfo
    mid = dt.datetime.now(ZoneInfo('America/Los_Angeles')).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    rows = stats.rows()
    if sum(r['t'] >= mid for r in rows) >= MAX_UPLOADS_PT_DAY: return False, 'daily upload cap reached', None
    ts = [r['t'] for r in rows if r['cat'] not in LONG_KINDS and r.get('kind') != 'extra']
    if any(t >= s.timestamp() - 3600 for t in ts): return False, f'slot {s:%H:%M} done, next in {next_slot_min():.0f} min', None
    if now - s > dt.timedelta(hours=3): return False, f'slot {s:%H:%M} missed, next in {next_slot_min():.0f} min', None
    if SLOT_KIND[i] == 'edit': return False, f'slot {s:%H:%M} = edit slot (home pc posts it), next in {next_slot_min():.0f} min', None
    return True, f'slot {s:%H:%M} ET open', SLOT_KIND[i]

def gate():
    # -> (go, why). cheap: runs before ollama install
    if quota_blocked(): return False, 'upload limit hit today'
    if MODE != 'auto': return True, f'forced: {MODE}'
    if JOB == 'long':
        k = long_due(); return (True, f'{k} due') if k else (False, 'no long-form due')
    ok, why, _ = short_slot()
    return ok, why

def upload(topic, cat, thumb=None, kind=''):
    if DRY: return print('dry run: not uploading') or True
    publish.enqueue()
    if not list(publish.Q.glob('*.mp4')): return print('nothing uploadable')
    r = publish.upload_next()
    if not r: return False
    stats.record(r[0], topic, cat, r[1].replace(' #shorts', ''), kind)
    if thumb and Path(thumb).exists(): publish.set_thumb(r[0], thumb)
    return True

def main():
    if not (SEC / 'token.json').exists() and not DRY: sys.exit('YT_TOKEN secret missing')
    if quota_blocked(): return print('upload limit hit today, skip until midnight pacific')
    try:
        for r in stats.scored(stats.refresh())[:8]:
            print(f"  {r['views']:>6} views {r['rate']:6.1f}/h  {r['cat']:<12} {r['title']}")
    except Exception as e: print('stats fail', str(e)[:80])

    if JOB == 'long' or MODE in LONG_KINDS:
        k = MODE if MODE in LONG_KINDS else long_due()
        if not k: return print('no long-form due')
        print(f'-> long-form: {k}', flush=True)
        try:
            if k == 'show':
                import show; mp4 = show.make()
            else:
                import meme; mp4 = meme.make_long()
            mark_long(k, bool(mp4))
            if mp4: upload(Path(mp4).stem, k, Path(mp4).with_suffix('.thumb.jpg'))
        except Exception: traceback.print_exc(); mark_long(k, False)
        return

    extra = MODE != 'auto'          # forced posts don't use up a slot
    ok, why, kind = short_slot()
    if MODE in ('sports', 'short', 'explain', 'memes'): ok, kind = True, {'short': 'focus'}.get(MODE, MODE)
    if MODE.startswith('city'): ok, kind = True, 'city'
    if MODE.startswith('topic:'): ok, kind = True, 'topic'
    if not ok: return print(why)
    print(why, '->', kind, flush=True)

    if kind == 'memes':
        import meme
        import random
        try: mp4 = meme.make_quick() if random.random() < QUICK_SHARE else meme.make()   # one-joke short / 8-meme comp
        except Exception: traceback.print_exc(); mp4 = None
        if mp4: meme.mark_made(); upload('memes', 'memes', kind='extra' if extra else ''); return
        print('no meme -> city edit instead', flush=True); kind = 'city'
    if kind == 'city':
        import city
        nm, _, fmt = (MODE[5:] if MODE.startswith('city:') else '').partition(':')
        try: mp4 = city.make(nm.strip() if nm.strip() in city.CITIES else None, fmt.strip() or None)
        except Exception: traceback.print_exc(); mp4 = None
        if mp4: upload(Path(mp4).stem, 'city', kind='extra' if extra else ''); return
        if not MODE.startswith('topic'): sys.exit('no city video made this run')   # no why-video fallback (user: memes/edits only)
    made = None
    if kind == 'topic':
        t0 = MODE[6:].strip(); todo = [t0]; cat = next((c for c, ts in auto.seeds().items() if t0 in ts), 'pop culture')
        auto.TOPIC_CAT[t0] = cat
    else:
        import random
        cat = ('sports' if kind == 'sports' else 'pop culture' if kind == 'explain' and random.random() < POP_SHARE
               else stats.pick_cat([c for c in auto.FOCUS if c != 'sports'])[0])
        todo = auto.pick(2, cat)[:MAX_TOPICS]
        for c2 in ([] if kind == 'sports' else ['pop culture'] + [c for c in auto.FOCUS if c not in ('sports', cat)]):   # category used up -> next one
            if todo: break
            print(f'  no topics left in {cat} -> {c2}', flush=True); cat = c2; todo = auto.pick(2, cat)[:MAX_TOPICS]
    for t in todo:
        print('->', t, flush=True)
        style = 'classic' if kind == 'focus' else 'explain'
        try: made = auto.make(t, auto.TOPIC_CAT.get(t, auto.CUR_CAT) or cat, style)
        except Exception: traceback.print_exc(); made = None
        for _ in range(3 if kind == 'topic' and not made else 0):   # forced topic: up to 16 script tries total
            try: made = auto.make(t, cat, style)
            except Exception: traceback.print_exc()
            if made: break
        with auto.DONE.open('a', encoding='utf-8') as f: f.write(t + '\n')   # never retry same topic
        if made: break
    if not made: sys.exit('no video made this run')
    ok = upload(t, auto.TOPIC_CAT.get(t, auto.CUR_CAT), kind='extra' if extra else '')
    if ok is False:   # quota -> let this topic come back later
        lines = auto.DONE.read_text(encoding='utf-8').splitlines()
        if lines and lines[-1] == t: auto.DONE.write_text('\n'.join(lines[:-1]) + '\n', encoding='utf-8')

if __name__ == '__main__':
    if sys.argv[1:] == ['gate']:
        go, why = gate(); print(why)
        lk = JOB == 'short' and MODE == 'auto' and long_due()
        if lk: print('long-form due:', lk)
        with open(os.environ.get('GITHUB_OUTPUT', os.devnull), 'a') as f:
            f.write(f"go={'true' if go else 'false'}\nlong={'true' if lk else 'false'}\n")
    else: main()
