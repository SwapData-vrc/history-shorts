# gh actions entry: make 1 video, upload it. oauth via env (YT_CLIENT_SECRET, YT_TOKEN json strings)
import os, sys, traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEC = ROOT / 'secrets'; SEC.mkdir(exist_ok=True)
for env, fn in (('YT_CLIENT_SECRET', 'client_secret.json'), ('YT_TOKEN', 'token.json')):
    v = os.environ.get(env, '').strip()
    if v: (SEC / fn).write_text(v, encoding='utf-8')

import auto, publish

MAX_TOPICS = 6

def main():
    if not (SEC / 'token.json').exists(): sys.exit('YT_TOKEN secret missing')
    made = None
    for t in auto.pick(2)[:MAX_TOPICS]:
        print('->', t, flush=True)
        try: made = auto.make(t, auto.CUR_CAT)
        except Exception: traceback.print_exc(); made = None
        with auto.DONE.open('a', encoding='utf-8') as f: f.write(t + '\n')   # never retry same topic
        if made: break
    if not made: sys.exit('no video made this run')
    publish.enqueue()          # song-in-app videos -> manual/, never uploaded here
    if not list(publish.Q.glob('*.mp4')): sys.exit('nothing uploadable this run')
    publish.upload_next()      # prints "posted ... -> https://youtube.com/shorts/<id>"

if __name__ == '__main__':
    main()
