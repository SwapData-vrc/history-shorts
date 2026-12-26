# yt uploader. needs secrets/client_secret.json (google cloud oauth desktop client)
#   python publish.py auth      one-time browser login -> secrets/token.json
#   python publish.py enqueue   out/*.mp4 -> queue/ (song-in-app ones -> manual/)
#   python publish.py next      upload oldest in queue/ -> published/
#   python publish.py status
import sys, shutil, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEC, OUT, Q, MAN, PUB = (ROOT / d for d in ('secrets', 'out', 'queue', 'manual', 'published'))
SCOPES = ['https://www.googleapis.com/auth/youtube.upload', 'https://www.googleapis.com/auth/youtube.readonly']  # readonly -> view counts
LOG = ROOT / 'publish.log'

def log(msg):
    line = f'{datetime.datetime.now():%Y-%m-%d %H:%M} {msg}'
    print(line); LOG.open('a', encoding='utf-8').write(line + '\n')

def creds():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    tok = SEC / 'token.json'
    if not tok.exists(): sys.exit('run: python publish.py auth')
    c = Credentials.from_authorized_user_file(str(tok))   # token's own scopes (upload, + readonly after re-auth)
    if not c.valid:
        c.refresh(Request()); tok.write_text(c.to_json())
    return c

def auth():
    from google_auth_oauthlib.flow import InstalledAppFlow
    cs = SEC / 'client_secret.json'
    if not cs.exists(): sys.exit(f'put your OAuth client file at {cs}')
    c = InstalledAppFlow.from_client_secrets_file(str(cs), SCOPES).run_local_server(port=0)
    (SEC / 'token.json').write_text(c.to_json()); print('saved token')

def meta(txt):
    lines = txt.read_text(encoding='utf-8').splitlines()
    manual = any(l.startswith('POSTING NOTE') for l in lines)
    lines = [l for l in lines if not l.startswith('POSTING NOTE')]
    while lines and not lines[0].strip(): lines.pop(0)
    return lines[0].strip(), '\n'.join(lines[1:]).strip(), manual

def enqueue():
    for d in (Q, MAN): d.mkdir(exist_ok=True)
    for mp4 in sorted(OUT.glob('*.mp4'), key=lambda p: p.stat().st_mtime):
        txt = mp4.with_suffix('.txt')
        if not txt.exists(): log(f'skip {mp4.name}: render incomplete'); continue
        _, _, manual = meta(txt)
        dst = MAN if manual else Q
        for f in (mp4, txt): shutil.move(str(f), dst / f.name)
        log(f'enqueued {mp4.name} -> {dst.name}/')

def upload_next():
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    vids = sorted(Q.glob('*.mp4'), key=lambda p: p.stat().st_mtime)
    if not vids: log('queue empty, nothing posted'); return
    mp4 = vids[0]; txt = mp4.with_suffix('.txt'); title, desc, _ = meta(txt)
    yt = build('youtube', 'v3', credentials=creds())
    body = dict(snippet=dict(title=title[:100], description=desc[:5000], categoryId='27',
                             tags=['history', 'shorts'] if '#shorts' in title else ['history', 'documentary']),
                status=dict(privacyStatus='public', selfDeclaredMadeForKids=False,
                            containsSyntheticMedia=False))  # generic tts narrator, no real person/event faked -> no label (user choice)
    from googleapiclient.errors import HttpError
    mf = MediaFileUpload(str(mp4), chunksize=-1, resumable=True)
    req = yt.videos().insert(part='snippet,status', body=body, media_body=mf)
    resp = None
    try:
        while resp is None: _, resp = req.next_chunk()
    except HttpError as e:
        if 'quota' in str(e).lower() or 'uploadLimitExceeded' in str(e):
            log(f'daily upload limit hit, {mp4.name} stays queued'); (ROOT / 'topics' / 'quota_hit.txt').write_text(str(datetime.datetime.utcnow().timestamp()))
            return None
        raise
    log(f"posted {mp4.name} -> https://youtube.com/shorts/{resp['id']} (status: {resp['status']['privacyStatus']})")
    try: mf.stream().close()   # uploader keeps the file open -> windows can't move it
    except Exception: pass
    del req, mf
    PUB.mkdir(exist_ok=True)
    for f in (mp4, txt): shutil.move(str(f), PUB / f.name)
    return resp['id'], title

def set_thumb(vid, path):
    # custom thumbnails need a phone-verified channel -> failure is fine
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    try:
        build('youtube', 'v3', credentials=creds()).thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(path), mimetype='image/jpeg')).execute()
        log(f'thumbnail set for {vid}')
    except Exception as e: log(f'thumbnail not set ({str(e)[:80]})')

def status():
    for d in (Q, MAN, PUB):
        print(f'{d.name}: {len(list(d.glob("*.mp4"))) if d.exists() else 0}')

if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'status'
    dict(auth=auth, enqueue=enqueue, next=upload_next, status=status)[cmd]()
