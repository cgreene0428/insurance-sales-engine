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
  legend     true/false, show the blue/red zone legend (default: only when no state badge)
  state      two-letter state code; draws the state map badge
  counties   county FIPS codes to highlight on the badge
  badge      badge style: card (default), dark, float, pin
  outline    white outline around the presenter in px (default 0 = none)
"""
import argparse
import glob
import json
import math
import os
import random

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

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
            img = cover(Image.open(c).convert("RGB"), W, H)
            img = ImageEnhance.Color(img).enhance(entry.get("saturation", 1.25))
            return img.convert("RGBA")
    return drawn_map_background(entry.get("video_id", "x"))


# ---------- layers ----------

def legibility_gradient(base, start_x=430, strength=185):
    g = Image.new("L", (W, 1))
    for x in range(W):
        g.putpixel((x, 0), 0 if x < start_x else min(strength, int((x - start_x) / (W - start_x) * strength * 1.4)))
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
    target_h = 610
    p = p.resize((int(p.width * target_h / p.height), target_h), Image.LANCZOS)
    max_w = 600
    if p.width > max_w:
        p = p.resize((max_w, int(p.height * max_w / p.width)), Image.LANCZOS)
    if outline:
        p = outlined(p, outline)
    x = -10
    y = H - p.height + 24  # crop slightly at the bottom edge
    drop_shadow(base, p, (x, y))
    return y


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


# ---------- state badge ----------

STATE_FIPS = {"AL": "01", "AK": "02", "AZ": "04", "AR": "05", "CA": "06", "CO": "08", "CT": "09", "DE": "10",
              "FL": "12", "GA": "13", "HI": "15", "ID": "16", "IL": "17", "IN": "18", "IA": "19", "KS": "20",
              "KY": "21", "LA": "22", "ME": "23", "MD": "24", "MA": "25", "MI": "26", "MN": "27", "MS": "28",
              "MO": "29", "MT": "30", "NE": "31", "NV": "32", "NH": "33", "NJ": "34", "NM": "35", "NY": "36",
              "NC": "37", "ND": "38", "OH": "39", "OK": "40", "OR": "41", "PA": "42", "RI": "44", "SC": "45",
              "SD": "46", "TN": "47", "TX": "48", "UT": "49", "VT": "50", "VA": "51", "WA": "53", "WV": "54",
              "WI": "55", "WY": "56"}
STATE_NAMES = {"AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
               "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia",
               "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
               "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts",
               "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
               "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico",
               "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
               "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
               "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
               "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming"}
_COUNTIES = None


def _rings(geom):
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    return [poly[0] for poly in polys]  # outer rings are enough at badge size


BADGE_STYLES = {
    # light card, pale county map, yellow counties, navy name bar
    "card": dict(card=WHITE + (245,), border=None, fill=(206, 220, 238), lines=(170, 188, 210),
                 hi=YELLOW, hi_line=BLACK, ring=RED, outline=0, label_bg=NAVY, label_fg=WHITE, pin=False),
    # navy card, white state, red counties, yellow name
    "dark": dict(card=NAVY + (240,), border=YELLOW, fill=WHITE, lines=(214, 222, 232),
                 hi=RED, hi_line=BLACK, ring=YELLOW, outline=0, label_bg=None, label_fg=YELLOW, pin=False),
    # no card: white state cut-out with heavy black outline, red counties, yellow tag
    "float": dict(card=None, border=None, fill=WHITE, lines=None,
                  hi=RED, hi_line=BLACK, ring=YELLOW, outline=6, label_bg=YELLOW, label_fg=BLACK, pin=False),
    # no card: yellow state, black outline, red counties, red map pin
    "pin": dict(card=None, border=None, fill=YELLOW, lines=None,
                hi=RED, hi_line=BLACK, ring=None, outline=6, label_bg=BLACK, label_fg=YELLOW, pin=True),
}


def _draw_pin(md, cx, cy, r, ss):
    """Map pin whose tip sits at (cx, cy)."""
    hy = cy - r * 2.2
    md.polygon([(cx - r * 0.82, hy + r * 0.55), (cx + r * 0.82, hy + r * 0.55), (cx, cy)], fill=BLACK)
    md.ellipse([cx - r - 3 * ss, hy - r - 3 * ss, cx + r + 3 * ss, hy + r + 3 * ss], fill=BLACK)
    md.polygon([(cx - r * 0.7, hy + r * 0.5), (cx + r * 0.7, hy + r * 0.5), (cx, cy - 4 * ss)], fill=RED)
    md.ellipse([cx - r, hy - r, cx + r, hy + r], fill=RED)
    md.ellipse([cx - r * 0.4, hy - r * 0.4, cx + r * 0.4, hy + r * 0.4], fill=WHITE)


def draw_state_badge(base, entry, box=(18, 16, 540, 230), style="card"):
    """State map from county boundaries with the video's counties highlighted."""
    global _COUNTIES
    st = entry.get("state")
    if not st or st not in STATE_FIPS:
        return
    S = BADGE_STYLES[style]
    if _COUNTIES is None:
        _COUNTIES = json.load(open(os.path.join(HERE, "data", "counties.json")))["features"]
    feats = [f for f in _COUNTIES if f["properties"]["STATE"] == STATE_FIPS[st]]
    hi = set(entry.get("counties") or [])
    rings = [(f["id"] in hi, r) for f in feats for r in _rings(f["geometry"])]
    lons = [x for _, r in rings for x, _ in r]
    lats = [y for _, r in rings for _, y in r]
    k = math.cos(math.radians((min(lats) + max(lats)) / 2))
    gw, gh = (max(lons) - min(lons)) * k, max(lats) - min(lats)

    bx, by, bw, bh = box
    pad = 12 if S["card"] else 0
    name = STATE_NAMES[st].upper()
    tall = gh / gw > 0.75  # tall states: name beside the map, not under it
    meas = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    lf = font(HEADLINE_FONT, 40)
    label_h = 0 if tall else 52
    side_w = int(max(meas.textlength(w, font=lf) for w in name.split())) + 34 if tall else 0
    extra = 30 if S["pin"] else 8  # room above the map for a pin
    mw, mh = bw - pad * 2 - side_w - 8, bh - label_h - pad * 2 - extra
    sc = min(mw / gw, mh / gh)
    mw2, mh2 = int(gw * sc), int(gh * sc)
    ss = 3  # supersample for smooth edges
    mg = 40 * ss
    m = Image.new("RGBA", (mw2 * ss + mg * 2, mh2 * ss + mg * 2), (0, 0, 0, 0))
    md = ImageDraw.Draw(m)

    def proj(r):
        return [((x - min(lons)) * k * sc * ss + mg, (max(lats) - y) * sc * ss + mg) for x, y in r]

    for is_hi, r in rings:
        if not is_hi:
            if S["lines"]:
                md.polygon(proj(r), fill=S["fill"], outline=S["lines"], width=ss)
            else:
                md.polygon(proj(r), fill=S["fill"], outline=S["fill"], width=ss)
    for is_hi, r in rings:
        if is_hi:
            md.polygon(proj(r), fill=S["hi"], outline=S["hi_line"], width=ss * 2)

    # group nearby highlighted counties; small groups get a ring (or a pin)
    boxes = []
    for f in feats:
        if f["id"] in hi:
            pts = [pt for r in _rings(f["geometry"]) for pt in proj(r)]
            boxes.append([min(q[0] for q in pts), min(q[1] for q in pts), max(q[0] for q in pts), max(q[1] for q in pts)])
    groups = []
    for bb in boxes:
        for g in groups:
            if bb[0] < g[2] + 30 * ss and bb[2] > g[0] - 30 * ss and bb[1] < g[3] + 30 * ss and bb[3] > g[1] - 30 * ss:
                g[:] = [min(g[0], bb[0]), min(g[1], bb[1]), max(g[2], bb[2]), max(g[3], bb[3])]
                break
        else:
            groups.append(list(bb))
    marks = []
    for g in groups:
        size = max(g[2] - g[0], g[3] - g[1])
        cx, cy = (g[0] + g[2]) / 2, (g[1] + g[3]) / 2
        if S["pin"]:
            marks.append((cx, cy))
        elif S["ring"] and size < 40 * ss:
            rad = size / 2 + 9 * ss
            md.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=S["ring"], width=4 * ss)

    m = m.resize((m.width // ss, m.height // ss), Image.LANCZOS)
    if S["outline"]:
        a = m.split()[3].point(lambda v: 255 if v > 60 else 0)
        grown = a.filter(ImageFilter.MaxFilter(S["outline"] * 2 + 1)).filter(ImageFilter.GaussianBlur(0.8))
        sil = Image.new("RGBA", m.size, BLACK + (0,))
        sil.putalpha(grown)
        sil.alpha_composite(m)
        m = sil
    if marks:  # pins drawn after the outline so they sit on top
        pl = Image.new("RGBA", (m.width * ss, m.height * ss), (0, 0, 0, 0))
        pd = ImageDraw.Draw(pl)
        for cx, cy in marks:
            _draw_pin(pd, cx, cy, 13 * ss, ss)
        m.alpha_composite(pl.resize(m.size, Image.LANCZOS))
    m = m.crop(m.getbbox())

    def label_img(w, h, lines):
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        if S["label_bg"]:
            d.rounded_rectangle([0, 0, w - 1, h - 1], 8, fill=S["label_bg"])
        f = min((fit_font(d, ln, HEADLINE_FONT, w - 16, 40, min_size=18) for ln in lines), key=lambda f: f.size)
        lh = f.size + 6
        ty = (h - lh * len(lines)) / 2
        for ln in lines:
            l, t, r, b = d.textbbox((0, 0), ln, font=f)
            d.text(((w - (r - l)) / 2 - l, ty - t + 3), ln, font=f, fill=S["label_fg"],
                   stroke_width=0 if S["label_bg"] else 3, stroke_fill=BLACK)
            ty += lh
        return img

    gap = 6
    if tall:
        lab = label_img(side_w - gap, min(m.height, 54 * len(name.split()) + 16), name.split())
        cw, ch = pad * 2 + m.width + side_w, pad * 2 + max(m.height, lab.height)
        mx, my = pad, pad + (ch - pad * 2 - m.height) // 2
        lx, ly = pad + m.width + gap, pad + (ch - pad * 2 - lab.height) // 2
    else:
        cw = max(m.width + pad * 2, 170)
        lab = label_img(min(cw - 16, max(170, int(meas.textlength(name, font=lf)) + 40)), label_h - 8, [name])
        ch = pad * 2 + m.height + gap + lab.height
        mx, my = (cw - m.width) // 2, pad
        lx, ly = (cw - lab.width) // 2, pad + m.height + gap
    card = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card)
    if S["card"]:
        cd.rounded_rectangle([0, 0, cw - 1, ch - 1], 14, fill=S["card"])
        if S["border"]:
            cd.rounded_rectangle([0, 0, cw - 1, ch - 1], 14, outline=S["border"], width=3)
    card.alpha_composite(m, (mx, my))
    card.alpha_composite(lab, (lx, ly))
    drop_shadow(base, card, (bx, by), offset=(5, 6), blur=7, opacity=170)


def render(entry, out_dir):
    base = load_background(entry)
    legibility_gradient(base, strength=entry.get("dim", 110))
    has_badge = entry.get("state") in STATE_FIPS
    if entry.get("legend", not has_badge):
        draw_legend(base)
    top = place_presenter(base, entry.get("pose", "double-point-right"), entry.get("outline", 0))
    if has_badge:
        h = max(190, min(260, top + 40 - 16))  # may overlap the very top of the head a little
        draw_state_badge(base, entry, box=(18, 16, 540, h), style=entry.get("badge", "card"))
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
