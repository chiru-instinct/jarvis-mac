"""Writes docs/icon.png (the orb app icon). Run by build.sh."""
import sys
from PIL import Image, ImageDraw

S = 1024
out = sys.argv[1] if len(sys.argv) > 1 else "docs/icon.png"
im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
ImageDraw.Draw(im).rounded_rectangle((60, 60, S - 60, S - 60), radius=230, fill=(24, 24, 30, 255))
orb = Image.new("RGBA", (S, S), (0, 0, 0, 0))
od = ImageDraw.Draw(orb)
for i in range(300, 0, -3):
    t = i / 300
    c = (int(40 + 120 * (1 - t)), int(40 + 130 * (1 - t)), int(110 + 140 * (1 - t)), 255)
    o = (1 - t) * 70
    od.ellipse((S / 2 - i + o, S / 2 - i + o, S / 2 + i + o, S / 2 + i + o), fill=c)
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).ellipse((S / 2 - 300, S / 2 - 300, S / 2 + 300, S / 2 + 300), fill=255)
im.paste(orb, (0, 0), mask)
im.save(out)
