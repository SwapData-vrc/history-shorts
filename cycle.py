# one scheduled tick: keep queue stocked, then post one (if logged in)
import subprocess, sys
from pathlib import Path
import publish

ROOT = Path(__file__).resolve().parent
MIN_QUEUE = 3

def qlen(): return len(list(publish.Q.glob('*.mp4'))) if publish.Q.exists() else 0

if qlen() < MIN_QUEUE:
    subprocess.run([sys.executable, str(ROOT / 'auto.py'), '-n', str(MIN_QUEUE - qlen())], cwd=ROOT)
if (publish.SEC / 'token.json').exists():
    publish.upload_next()
else:
    publish.log('not logged in (python publish.py auth) - made videos only')
