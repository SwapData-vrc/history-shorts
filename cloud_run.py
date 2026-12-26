# gh actions entry: refresh view stats, make 1 short (+ meme comp every 12h), upload. oauth via env
import os, sys, time, traceback, datetime as dt
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEC = ROOT / 'secrets'; SEC.mkdir(exist_ok=True)
for env, fn in (('YT_CLIENT_SECRET', 'client_secret.json'), ('YT_TOKEN', 'token.json')):
    v = os.environ.get(env, '').strip()
    if v: (SEC / fn).write_text(v, encoding='utf-8')

import auto, publish, stats, meme

MAX_TOPICS = 10
QUOTA = ROOT / 'topics' / 'quota_hit.txt'

def quota_blocked():
    # yt upload quota resets at midnight pacific
    try: hit = float(QUOTA.read_text().strip())
    except Exception: return False
    from zoneinfo import ZoneInfo
    pt = dt.datetime.now(ZoneInfo('America/Los_Angeles'))
    return hit >= pt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

DAILY = int(os.environ.get('DAILY_UPLOADS', '6'))   # 10k units/day / 1600 per upload -> 6
GAP_H = 24 / DAILY - .5                                # spread them out, small slack for run drift

def gate():
    # -> (go, why). cheap: runs before ollama install
    if quota_blocked(): return False, 'upload limit hit today'
    from zoneinfo import ZoneInfo
    pt = dt.datetime.now(ZoneInfo('America/Los_Angeles'))
    mid = pt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    ts = [r['t'] for r in stats.rows()]
    today = [t for t in ts if t >= mid]
    if len(today) >= DAILY: return False, f'{len(today)} posted today (max {DAILY})'
    if ts and time.time() - max(ts) < GAP_H * 3600:
        return False, f'next slot in {(GAP_H * 3600 - (time.time() - max(ts))) / 60:.0f} min'
    return True, 'slot open'

def upload(topic, cat):
    publish.enqueue()          # song-in-app videos -> manual/, never uploaded here
    if not list(publish.Q.glob('*.mp4')): return print('nothing uploadable')
    r = publish.upload_next()
    if r: stats.record(r[0], topic, cat, r[1].replace(' #shorts', '')); return True
    return False

def main():
    if not (SEC / 'token.json').exists(): sys.exit('YT_TOKEN secret missing')
    if quota_blocked(): return print('upload limit hit today, skip until midnight pacific')
    try:
        for r in stats.scored(stats.refresh())[:8]:
            print(f"  {r['views']:>6} views {r['rate']:6.1f}/h  {r['cat']:<12} {r['title']}")
    except Exception as e: print('stats fail', str(e)[:80])

    if meme.due():   # meme comp takes this slot; falls back to a normal short if it fails
        print('-> meme compilation', flush=True)
        try:
            if meme.make():
                meme.mark_made()
                upload('memes', 'memes'); return
        except Exception: traceback.print_exc()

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
