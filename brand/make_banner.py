# 2560x1440 yt banner. usage: python make_banner.py ["Channel Name"]
import sys
from PIL import Image, ImageDraw, ImageFont
from pathlib import Path

NAME = sys.argv[1] if len(sys.argv) > 1 else 'Past Tense'
TAG = 'Short history facts, with the sources.'
W, H = 2560, 1440; GOLD = (226, 176, 64); CREAM = (242, 232, 212); BG = (24, 21, 18)
SAFE = (507, 508, 2053, 932)       # visible on every device
here = Path(__file__).parent
import sys; sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine.draw import font, FB, FR

im = Image.new('RGB', (W, H), BG); d = ImageDraw.Draw(im)

# faint timeline rail across full width (tv/desktop show more)
ry = 1040
d.line((0, ry, W, ry), fill=(52, 46, 38), width=4)
for i, yr in enumerate(range(1450, 2050, 50)):
    x = 90 + i * (W - 180) / 11
    d.ellipse((x - 9, ry - 9, x + 9, ry + 9), fill=(70, 62, 50))
    f = font(FR, 30); tw = d.textlength(str(yr), font=f)
    d.text((x - tw / 2, ry + 22), str(yr), font=f, fill=(78, 70, 58))

# icon + name + tagline, centered in safe area
icon = Image.open(here / 'pfp.png').resize((330, 330), Image.LANCZOS)
fn = font(FB, 150); ft = font(FR, 58)
nw, tw = d.textlength(NAME, font=fn), d.textlength(TAG, font=ft)
gap = 60; block = 330 + gap + max(nw, tw)
x0 = (W - block) / 2; cy = (SAFE[1] + SAFE[3]) / 2
im.paste(icon, (int(x0), int(cy - 165)))
tx = x0 + 330 + gap
d.text((tx, cy - 150), NAME, font=fn, fill=CREAM)
d.text((tx + 6, cy + 45), TAG, font=ft, fill=GOLD)
assert x0 >= SAFE[0] and x0 + block <= SAFE[2], 'name too long for safe area'

im.save(here / 'banner.png')
# preview w/ safe area outline
p = im.copy(); ImageDraw.Draw(p).rectangle(SAFE, outline=(255, 0, 0), width=4)
p.resize((1280, 720)).save(here / 'banner_safe_preview.png')
