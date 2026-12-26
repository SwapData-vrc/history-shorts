# edge-tts narration + word timings (free, no key)
import asyncio, json, hashlib, subprocess, time
from pathlib import Path
import numpy as np
import edge_tts, imageio_ffmpeg

FF = imageio_ffmpeg.get_ffmpeg_exe()
SR = 48000
CACHE = Path(__file__).resolve().parent.parent / 'cache' / 'tts'

async def _tts(text, voice, rate, mp3):
    c = edge_tts.Communicate(text, voice, rate=rate, boundary='WordBoundary')
    words = []
    with open(mp3, 'wb') as f:
        async for ch in c.stream():
            if ch['type'] == 'audio': f.write(ch['data'])
            elif ch['type'] == 'WordBoundary':
                words.append(dict(w=ch['text'], t=ch['offset'] / 1e7, d=ch['duration'] / 1e7))
    return words

def say(text, voice, rate='+0%'):
    # -> (mono float32 @SR, [{w,t,d}])
    CACHE.mkdir(parents=True, exist_ok=True)
    k = hashlib.sha1(f'{text}|{voice}|{rate}'.encode()).hexdigest()[:12]
    mp3, js = CACHE / f'{k}.mp3', CACHE / f'{k}.json'
    if not js.exists():
        for i in range(5):  # service drops conns intermittently
            try: words = asyncio.run(_tts(text, voice, rate, mp3)); break
            except edge_tts.exceptions.EdgeTTSException:
                if i == 4: raise
                time.sleep(2 + 3 * i)
        js.write_text(json.dumps(words))
    words = json.loads(js.read_text())
    raw = subprocess.run([FF, '-loglevel', 'error', '-i', str(mp3), '-f', 'f32le', '-ac', '1',
                          '-ar', str(SR), '-'], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy(), words
