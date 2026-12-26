# 800x800 channel pfp. drawn 4x then downsampled
from PIL import Image, ImageDraw
from pathlib import Path

S = 3200; GOLD = (226, 176, 64); CREAM = (242, 232, 212); BG = (24, 21, 18)
im = Image.new('RGB', (S, S), BG); d = ImageDraw.Draw(im)
c = S / 2
# thin inner ring, well inside yt circle crop
r = S * .40; d.ellipse((c - r, c - r, c + r, c + r), outline=GOLD, width=int(S * .018))

top, bot, hw, neck = S * .30, S * .70, S * .13, S * .018
lw = int(S * .022)
# glass: two trapezoid halves joined at neck
L = [(c - hw, top), (c - neck, c), (c - hw, bot)]
R = [(c + hw, top), (c + neck, c), (c + hw, bot)]
for pts in (L, R): d.line(pts, fill=CREAM, width=lw, joint='curve')
# sand: top remaining, falling stream, bottom pile
inset = S * .035
d.polygon([(c - hw + inset * 1.6, top + S * .07), (c + hw - inset * 1.6, top + S * .07), (c, c - S * .025)], fill=GOLD)
d.line([(c, c), (c, bot - S * .09)], fill=GOLD, width=int(S * .008))
d.polygon([(c - hw + inset, bot - S * .012), (c + hw - inset, bot - S * .012), (c, bot - S * .10)], fill=GOLD)
# caps
cw, ch = hw + S * .045, S * .03
d.rounded_rectangle((c - cw, top - ch, c + cw, top + S * .004), int(ch / 3), fill=GOLD)
d.rounded_rectangle((c - cw, bot - S * .004, c + cw, bot + ch), int(ch / 3), fill=GOLD)

out = Path(__file__).parent
im.resize((800, 800), Image.LANCZOS).save(out / 'pfp.png')
# preview as yt shows it (circle crop)
p = im.resize((400, 400), Image.LANCZOS); m = Image.new('L', (1600, 1600), 0)
ImageDraw.Draw(m).ellipse((0, 0, 1599, 1599), fill=255)
w = Image.new('RGB', (400, 400), (255, 255, 255)); w.paste(p, (0, 0), m.resize((400, 400), Image.LANCZOS))
w.save(out / 'pfp_preview.png')
