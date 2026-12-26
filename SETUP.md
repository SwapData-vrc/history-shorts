# History Shorts setup

## 1. Engine (one time)

1. Python 3.11 or newer.
2. Install packages:
   ```
   pip install requests numpy pillow edge-tts imageio-ffmpeg yt-dlp google-api-python-client google-auth-oauthlib
   ```
3. Install Ollama (ollama.com), then:
   ```
   ollama pull gemma3:4b
   ```
   Ollama must be running when videos are made (it starts with Windows by default).
4. Test:
   ```
   python auto.py -n 1
   ```
   The video lands in `queue\` (or `manual\` if it needs a song added in the YouTube app).

## 2. Commands

| Command | What it does |
|---|---|
| `python auto.py -n 3` | Make 3 videos automatically |
| `python auto.py -t "Moon tree"` | Make a video from one Wikipedia article |
| `python shorts.py topics\x.json` | Render a hand-written topic file |
| `python publish.py status` | Count videos in queue / manual / published |
| `python publish.py next` | Upload the oldest queued video now |
| `python cycle.py` | Make videos if the queue is low, then post one |

Topic ideas: add Wikipedia article titles to `topics\seeds.txt`. The engine also pulls from Wikipedia's "Unusual articles" list for niche topics. Topics about drugs, alcohol, sex or graphic violence are skipped.

Channel name: change `CH` at the top of `auto.py` and the `"channel"` field in hand-written topics.

## 3. YouTube API (one time)

1. Go to console.cloud.google.com and create a project.
2. APIs & Services > Library > enable **YouTube Data API v3**.
3. APIs & Services > OAuth consent screen > **External**. Add your Google account under **Test users**.
4. APIs & Services > Credentials > **Create credentials > OAuth client ID > Desktop app**. Download the JSON.
5. Save it as `secrets\client_secret.json` in this folder.
6. Run `python publish.py auth`. A browser opens; log in and pick the channel.
7. Run `python publish.py next` once to check an upload works.

Limits to know:
- Until Google audits your API project, uploads are forced to **private**. Switch them to public in YouTube Studio, or apply for the audit ("YouTube API Services - Audit and Quota Extension Form").
- While the consent screen is in "Testing" mode, the login expires after 7 days. Run `python publish.py auth` again when uploads start failing.

## 4. Automatic posting

```
powershell -ExecutionPolicy Bypass -File schedule.ps1 -Hours 1
```

Every hour this makes new videos if fewer than 3 are queued, then uploads one. It only runs while the PC is on. Log: `publish.log`.

Stop it:
```
schtasks /Delete /TN HistoryShortsPublish /F
```

## 5. Music

- Default: generated background music and sound effects.
- `"music": "app"` in a topic: no song in the file. It goes to `manual\`; post it from the YouTube app and pick a song from the Shorts sound library (licensed).
- `"music": {"file": "music/track.mp3"}`: use a royalty-free track (e.g. YouTube Audio Library).
- Don't put copyrighted songs in the files yourself; Content ID will claim or mute the video.
