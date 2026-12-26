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
DAILY = int(os.environ.get('DAILY_UPLOADS', '2'))   # shorts/day. feed went quiet at 6-8/day -> 2 while it recovers
GAP_H = 24 / DAILY - .5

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

def mark_long(k):
    d = long_last(); d[k] = int(time.time()); LONG.write_text(json.dumps(d))

def short_slot():
    from zoneinfo import ZoneInfo
    pt = dt.datetime.now(ZoneInfo('America/Los_Angeles'))
    mid = pt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    ts = [r['t'] for r in stats.rows() if r['cat'] not in LONG_KINDS]
    today = [t for t in ts if t >= mid]
    if len(today) >= DAILY: return False, f'{len(today)} shorts today (max {DAILY})'
    if ts and time.time() - max(ts) < GAP_H * 3600:
        return False, f'next short in {(GAP_H * 3600 - (time.time() - max(ts))) / 60:.0f} min'
    return True, 'short slot open'

def gate():
    # -> (go, why). cheap: runs before ollama install
    if quota_blocked(): return False, 'upload limit hit today'
    k = long_due()
    if k: return True, f'{k} due'
    return short_slot()

def upload(topic, cat, thumb=None):
    publish.enqueue()
    if not list(publish.Q.glob('*.mp4')): return print('nothing uploadable')
    r = publish.upload_next()
    if not r: return False
    stats.record(r[0], topic, cat, r[1].replace(' #shorts', ''))
    if thumb and Path(thumb).exists(): publish.set_thumb(r[0], thumb)
    return True

def main():
    if not (SEC / 'token.json').exists(): sys.exit('YT_TOKEN secret missing')
    if quota_blocked(): return print('upload limit hit today, skip until midnight pacific')
    try:
        for r in stats.scored(stats.refresh())[:8]:
            print(f"  {r['views']:>6} views {r['rate']:6.1f}/h  {r['cat']:<12} {r['title']}")
    except Exception as e: print('stats fail', str(e)[:80])

    k = long_due()
    if k:
        print(f'-> long-form: {k}', flush=True)
        try:
            if k == 'show':
                import show; mp4 = show.make()
            else:
                import meme; mp4 = meme.make_long()
            mark_long(k)   # mark even on fail -> no retry loop eating every run; next try in LONG_EVERY_D
            if mp4:
                upload(Path(mp4).stem, k, Path(mp4).with_suffix('.thumb.jpg'))
                return
        except Exception: traceback.print_exc(); mark_long(k)
        ok, why = short_slot()
        if not ok: return print(why)

    made = None
    for t in auto.pick(2)[:MAX_TOPICS]:
        print('->', t, flush=True)
        try: made = auto.make(t, auto.TOPIC_CAT.get(t, auto.CUR_CAT))
        except Exception: traceback.print_exc(); made = None
        with auto.DONE.open('a', encoding='utf-8') as f: f.write(t + '\n')   # never retry same topic
        if made: break
    if not made: sys.exit('no video made this run')
    ok = upload(t, auto.TOPIC_CAT.get(t, auto.CUR_CAT))
    if ok is False:   # quota -> let this topic come back later
        lines = auto.DONE.read_text(encoding='utf-8').splitlines()
        if lines and lines[-1] == t: auto.DONE.write_text('\n'.join(lines[:-1]) + '\n', encoding='utf-8')

if __name__ == '__main__':
    if sys.argv[1:] == ['gate']:
        go, why = gate(); print(why)
        with open(os.environ.get('GITHUB_OUTPUT', os.devnull), 'a') as f: f.write(f"go={'true' if go else 'false'}\n")
    else: main()
