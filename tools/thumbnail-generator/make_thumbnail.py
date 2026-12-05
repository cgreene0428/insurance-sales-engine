#!/usr/bin/env python3
"""Flood map video thumbnail generator (The Flood Insurance Guru).

Hybrid approach: background art can come from an AI image (or any photo),
but every word, the presenter cutout and the logo are drawn here in code,
so spelling is always exact.

Usage:
  python3 make_thumbnail.py                       # render every entry in map_videos.json
  python3 make_thumbnail.py --only tIC0x4sxDtI    # render one video
  python3 make_thumbnail.py --area "Sevier County, TN" --towns "Gatlinburg,Sevierville"

Entry fields (map_videos.json):
  video_id   YouTube id, used for the output file name
  area       big headline, e.g. "Sevier County, TN"
  towns      list of names shown on the small strip (optional)
  hook       question box text (default "IN A FLOOD ZONE NOW?")
  pose       presenter cutout name in assets/presenter/ (default double-point-right)
  bg         background image path; falls back to assets/backgrounds/<video_id>.*,
             then assets/backgrounds/default.*, then a drawn flood-map background
  legend     true/false, show the blue/red zone legend (default true)
  outline    white outline around the presenter in px (default 0 = none)
"""
import argparse
import glob
import json
import math
import os
import random

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")
W, H = 1280, 720

HEADLINE_FONT = os.path.join(ASSETS, "brand", "Anton-Regular.ttf")
STRIP_FONT = "/usr/share/fonts/opentype/inter/Inter-ExtraBold.otf"

YELLOW = (255, 214, 0)
RED = (215, 25, 28)
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
ZONE_BLUE = (30, 144, 255)
ZONE_RED = (235, 40, 40)
NAVY = (10, 32, 66)


# ---------- helpers ----------

def font(path, size):
    return ImageFont.truetype(path, size)


def fit_font(draw, text, path, max_w, max_size, min_size=24, stroke=0):
    size = max_size
    while size > min_size:
        f = font(path, size)
        l, t, r, b = draw.textbbox((0, 0), text, font=f, stroke_width=stroke)
        if r - l <= max_w:
            return f
        size -= 2
    return font(path, min_size)


def cover(img, w, h):
    s = max(w / img.width, h / img.height)
    img = img.resize((math.ceil(img.width * s), math.ceil(img.height * s)), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def outlined(img, px, color=WHITE):
    """Return the RGBA cutout with a solid outline of px pixels around it."""
    pad = px * 2
    canvas = Image.new("RGBA", (img.width + pad * 2, img.height + pad * 2), (0, 0, 0, 0))
    canvas.paste(img, (pad, pad), img)
    a = canvas.split()[3].point(lambda v: 255 if v > 40 else 0)
    grown = a.filter(ImageFilter.MaxFilter(px * 2 + 1)).filter(ImageFilter.GaussianBlur(1))
    ring = Image.new("RGBA", canvas.size, color + (0,))
    ring.putalpha(grown)
    ring.alpha_composite(canvas)
    return ring


def drop_shadow(base, layer, xy, offset=(10, 12), blur=14, opacity=170):
    a = layer.split()[3].point(lambda v: v * opacity // 255)
    sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    sh.putalpha(a)
    sh = sh.filter(ImageFilter.GaussianBlur(blur))
    base.alpha_composite(sh, (xy[0] + offset[0], xy[1] + offset[1]))
    base.alpha_composite(layer, xy)


# ---------- background ----------

def drawn_map_background(seed):
    """Stylised aerial flood map: terrain, roads, a river, current (blue)
    and new (red) flood zone overlays. Used when no art is supplied."""
    rnd = random.Random(seed)
    small = Image.new("RGB", (W // 8, H // 8))
    px = small.load()
    for y in range(small.height):
        for x in range(small.width):
            g = rnd.randint(-14, 14)
            px[x, y] = (62 + g, 84 + g, 52 + g)
    bg = small.resize((W, H), Image.BICUBIC).filter(ImageFilter.GaussianBlur(6)).convert("RGBA")
    d = ImageDraw.Draw(bg)
    # roads
    for _ in range(14):
        if rnd.random() < 0.5:
            y = rnd.randint(0, H); d.line([(0, y), (W, y + rnd.randint(-120, 120))], fill=(196, 190, 170), width=rnd.choice([3, 4, 6]))
        else:
            x = rnd.randint(0, W); d.line([(x, 0), (x + rnd.randint(-160, 160), H)], fill=(196, 190, 170), width=rnd.choice([3, 4, 6]))
    # river path
    pts, y = [], H * rnd.uniform(0.35, 0.6)
    for x in range(-40, W + 80, 40):
        y += rnd.uniform(-28, 28)
        pts.append((x, y))
    zones = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    zd = ImageDraw.Draw(zones)
    zd.line(pts, fill=ZONE_RED + (120,), width=250, joint="curve")
    zd.line(pts, fill=ZONE_BLUE + (150,), width=130, joint="curve")
    zones = zones.filter(ImageFilter.GaussianBlur(5))
    bg.alpha_composite(zones)
    d = ImageDraw.Draw(bg)
    d.line(pts, fill=(28, 70, 120), width=26, joint="curve")
    return bg


def load_background(entry):
    cands = []
    if entry.get("bg"):
        cands.append(entry["bg"] if os.path.isabs(entry["bg"]) else os.path.join(HERE, entry["bg"]))
    cands += glob.glob(os.path.join(ASSETS, "backgrounds", entry.get("video_id", "-") + ".*"))
    cands += glob.glob(os.path.join(ASSETS, "backgrounds", "default.*"))
    for c in cands:
        if os.path.exists(c):
            return cover(Image.open(c).convert("RGB"), W, H).convert("RGBA")
    return drawn_map_background(entry.get("video_id", "x"))


# ---------- layers ----------

def legibility_gradient(base, start_x=430):
    g = Image.new("L", (W, 1))
    for x in range(W):
        g.putpixel((x, 0), 0 if x < start_x else min(185, int((x - start_x) / (W - start_x) * 260)))
    g = g.resize((W, H))
    dark = Image.new("RGBA", (W, H), (5, 12, 25, 255))
    dark.putalpha(g)
    base.alpha_composite(dark)
    # bottom vignette
    v = Image.new("L", (1, H))
    for y in range(H):
        v.putpixel((0, y), max(0, int((y - H * 0.6) / (H * 0.4) * 150)))
    vd = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    vd.putalpha(v.resize((W, H)))
    base.alpha_composite(vd)


def place_presenter(base, pose, outline=0):
    path = os.path.join(ASSETS, "presenter", pose + ".png")
    p = Image.open(path).convert("RGBA")
    target_h = 650
    p = p.resize((int(p.width * target_h / p.height), target_h), Image.LANCZOS)
    max_w = 600
    if p.width > max_w:
        p = p.resize((max_w, int(p.height * max_w / p.width)), Image.LANCZOS)
    if outline:
        p = outlined(p, outline)
    x = -10
    y = H - p.height + 24  # crop slightly at the bottom edge
    drop_shadow(base, p, (x, y))


def text_layer(text, f, fill, stroke, stroke_fill=BLACK):
    tmp = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    l, t, r, b = tmp.textbbox((0, 0), text, font=f, stroke_width=stroke)
    img = Image.new("RGBA", (r - l + 20, b - t + 20), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((10 - l, 10 - t), text, font=f, fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)
    return img


def split_area(area):
    """Headline is one or two lines; split long names at ' & ' or the comma."""
    area = area.upper()
    if len(area) <= 18:
        return [area]
    if " & " not in area and " COUNTY, " in area:
        name, rest = area.split(" COUNTY, ", 1)
        return [name, "COUNTY, " + rest]
    for sep in (" & ", ", "):
        if sep in area:
            a, b = area.split(sep, 1)
            return [a + (" &" if sep == " & " else ","), b]
    words = area.split()
    mid = len(words) // 2
    return [" ".join(words[:mid]), " ".join(words[mid:])]


def draw_text_block(base, entry):
    d = ImageDraw.Draw(base)
    x0, x1 = 600, 1250
    max_w = x1 - x0
    y = 132

    # 1) area headline (white, heavy black stroke)
    one = entry["area"].upper()
    if fit_font(d, one, HEADLINE_FONT, max_w, 128, stroke=7).size >= 84:
        lines = [one]  # fits on one line at a readable size
    else:
        lines = split_area(entry["area"])
    max_size = 128 if len(lines) == 1 else 104
    f = min((fit_font(d, ln, HEADLINE_FONT, max_w, max_size, stroke=7) for ln in lines), key=lambda f: f.size)
    for ln in lines:
        lay = text_layer(ln, f, WHITE, 7)
        drop_shadow(base, lay, (x1 - lay.width + 10, y), offset=(5, 6), blur=6, opacity=200)
        y += lay.height - 22

    # 2) NEW FLOOD MAPS banner (yellow on red, slight tilt)
    y += 10
    bf = fit_font(d, "NEW FLOOD MAPS", HEADLINE_FONT, max_w - 50, 104, stroke=0)
    t = text_layer("NEW FLOOD MAPS", bf, YELLOW, 4)
    banner = Image.new("RGBA", (t.width + 46, t.height + 6), RED + (255,))
    ImageDraw.Draw(banner).rectangle([0, 0, banner.width - 1, banner.height - 1], outline=BLACK, width=5)
    banner.alpha_composite(t, (23, 3))
    banner = banner.rotate(2.5, expand=True, resample=Image.BICUBIC)
    drop_shadow(base, banner, (x1 - banner.width + 12, y), offset=(8, 10), blur=10)
    y += banner.height + 14

    # 3) towns strip
    towns = entry.get("towns") or []
    if towns:
        s = "  •  ".join(t.upper() for t in towns)
        sf = fit_font(d, s, STRIP_FONT, max_w - 40, 34, min_size=20)
        tl = text_layer(s, sf, WHITE, 0)
        plate = Image.new("RGBA", (tl.width + 24, tl.height + 4), NAVY + (235,))
        plate.alpha_composite(tl, (12, 2))
        base.alpha_composite(plate, (x1 - plate.width + 10, y))
        y += plate.height + 14

    # 4) hook box (black text on yellow)
    hook = entry.get("hook", "IN A FLOOD ZONE NOW?").upper()
    hf = fit_font(d, hook, HEADLINE_FONT, max_w - 60, 70)
    ht = text_layer(hook, hf, BLACK, 0)
    box = Image.new("RGBA", (ht.width + 40, ht.height + 8), YELLOW + (255,))
    ImageDraw.Draw(box).rectangle([0, 0, box.width - 1, box.height - 1], outline=BLACK, width=5)
    box.alpha_composite(ht, (20, 4))
    drop_shadow(base, box, (x1 - box.width + 10, max(y, H - box.height - 40)), offset=(7, 9), blur=8)


def draw_logo(base):
    logo = Image.open(os.path.join(ASSETS, "brand", "logo.png")).convert("RGBA")
    lw = 220
    logo = logo.resize((lw, int(logo.height * lw / logo.width)), Image.LANCZOS)
    pad = 12
    card = Image.new("RGBA", (logo.width + pad * 2, logo.height + pad * 2), (0, 0, 0, 0))
    ImageDraw.Draw(card).rounded_rectangle([0, 0, card.width - 1, card.height - 1], 16, fill=WHITE + (245,))
    card.alpha_composite(logo, (pad, pad))
    drop_shadow(base, card, (W - card.width - 22, 14), offset=(4, 5), blur=6, opacity=140)


def draw_legend(base):
    d = ImageDraw.Draw(base)
    f = font(STRIP_FONT, 22)
    x, y = 22, 22
    items = [(ZONE_BLUE, "OLD FLOOD ZONE"), (ZONE_RED, "NEW FLOOD ZONE")]
    wbox = 58 + max(int(d.textlength(lbl, font=f)) for _, lbl in items) + 16
    card = Image.new("RGBA", (wbox, 92), (0, 0, 0, 0))
    ImageDraw.Draw(card).rounded_rectangle([0, 0, wbox - 1, 91], 12, fill=(255, 255, 255, 235))
    cd = ImageDraw.Draw(card)
    for i, (c, label) in enumerate(items):
        cy = 14 + i * 38
        cd.rectangle([14, cy, 44, cy + 26], fill=c, outline=BLACK, width=2)
        cd.text((56, cy + 1), label, font=f, fill=BLACK)
    base.alpha_composite(card, (x, y))


def render(entry, out_dir):
    base = load_background(entry)
    legibility_gradient(base)
    if entry.get("legend", True):
        draw_legend(base)
    place_presenter(base, entry.get("pose", "double-point-right"), entry.get("outline", 0))
    draw_text_block(base, entry)
    draw_logo(base)
    os.makedirs(out_dir, exist_ok=True)
    name = entry.get("video_id") or entry["area"].lower().replace(" ", "-").replace(",", "")
    path = os.path.join(out_dir, name + ".png")
    base.convert("RGB").save(path, optimize=True)
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=os.path.join(HERE, "map_videos.json"))
    ap.add_argument("--only", help="render just this video_id")
    ap.add_argument("--area"); ap.add_argument("--towns"); ap.add_argument("--hook")
    ap.add_argument("--pose"); ap.add_argument("--bg"); ap.add_argument("--video-id")
    ap.add_argument("--out", default=os.path.join(HERE, "out"))
    a = ap.parse_args()
    if a.area:
        e = {"area": a.area, "towns": [t.strip() for t in (a.towns or "").split(",") if t.strip()]}
        for k in ("hook", "pose", "bg"):
            if getattr(a, k):
                e[k] = getattr(a, k)
        if a.video_id:
            e["video_id"] = a.video_id
        entries = [e]
    else:
        entries = json.load(open(a.data))
        if a.only:
            entries = [e for e in entries if e.get("video_id") == a.only]
    for e in entries:
        print(render(e, a.out))


if __name__ == "__main__":
    main()
