#!/usr/bin/env python3
"""Flood Insurance Guru thumbnail builder.

Every thumbnail shares one system: Chris cut out on the left with a white
sticker edge, a short headline top right in Inter Black, one proof element
lower right, brand navy, and the same accent colors. Text is always drawn
here, never by an image model, so it is spelled exactly as written.

Usage:
  make_thumbnail.py spec.json out.jpg            # 1280x720 JPG + out_check.jpg
  make_thumbnail.py --cutout photo.jpg pose.png  # cut Chris out of a photo or frame

Spec (see references/thumbnails.md for all fields and examples):
{
  "layout": "question" | "versus" | "result" | "guide",
  "background": "bg.jpg",            # photo, video frame or AI scene (no text in it)
  "person": "pose_pointing.png",     # transparent PNG (or any photo: cut out automatically)
  "headline": [{"text": "IS AE BAD?", "style": "band", "highlight": ["BAD?"]}],
  ...layout fields...
}
"""
import json, os, re, sys
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
BRAND = json.load(open(os.path.join(HERE, "..", "references", "thumbnail-brand.json")))
W, H = 1280, 720
C = {k: tuple(int(v.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)) for k, v in BRAND["colors"].items()}
FONT = BRAND["font"]
MAX_WORDS = BRAND["max_headline_words"]
# YouTube draws the duration over the bottom-right corner.
TIMESTAMP_BOX = (W - 150, H - 60, W, H)


def font(size):
    return ImageFont.truetype(FONT, size)


# ---------- images ----------

def cover(img, w, h):
    return ImageOps.fit(img.convert("RGB"), (w, h), Image.LANCZOS, centering=(0.5, 0.45))


def cutout(img):
    """Return RGBA with the background removed (no-op if already transparent)."""
    if img.mode == "RGBA" and img.getextrema()[3][0] < 250:
        return img
    from rembg import remove, new_session  # imported only when needed
    out = remove(img.convert("RGB"), session=new_session("u2net_human_seg"))
    bbox = out.getchannel("A").point(lambda a: 255 if a > 20 else 0).getbbox()
    return out.crop(bbox) if bbox else out


def sticker(person, edge=10):
    """White sticker outline plus a soft shadow, like the best old thumbnails."""
    a = person.getchannel("A")
    pad = edge * 3
    canvas = Image.new("RGBA", (person.width + pad * 2, person.height + pad * 2))
    big_a = Image.new("L", canvas.size); big_a.paste(a, (pad, pad))
    outline = big_a.filter(ImageFilter.MaxFilter(edge * 2 + 1))
    shadow = outline.filter(ImageFilter.GaussianBlur(14)).point(lambda v: v * 0.55)
    canvas.paste((0, 0, 0, 255), (8, 10), shadow)
    canvas.paste(C["white"] + (255,), (0, 0), outline)
    canvas.alpha_composite(person, (pad, pad))
    return canvas, pad


def rounded(img, radius, border=0, border_color=(255, 255, 255)):
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius, fill=255)
    out = Image.new("RGBA", img.size); out.paste(img.convert("RGB"), (0, 0), mask)
    if border:
        ImageDraw.Draw(out).rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius, outline=border_color + (255,), width=border)
    return out


def drop_shadow(layer, offset=(6, 8), blur=10, opacity=0.6):
    sh = Image.new("RGBA", layer.size)
    sh.paste((0, 0, 0, int(255 * opacity)), (0, 0), layer.getchannel("A"))
    sh = sh.filter(ImageFilter.GaussianBlur(blur))
    out = Image.new("RGBA", layer.size)
    out.alpha_composite(sh, offset); out.alpha_composite(layer)
    return out


# ---------- text ----------

def fit_size(text, max_w, max_h, start=200, stroke_ratio=0.08):
    for size in range(start, 20, -2):
        f = font(size); s = round(size * stroke_ratio)
        l, t, r, b = f.getbbox(text, stroke_width=s)
        if r - l <= max_w and b - t <= max_h:
            return size
    return 20


def draw_words(draw, xy, text, size, highlight, fill, accent, stroke, stroke_fill):
    """Draw text word by word so highlighted words get the accent color."""
    f = font(size); x, y = xy; space = f.getlength(" ")
    for w in text.split(" "):
        draw.text((x, y), w, font=f, fill=accent if w in highlight else fill, stroke_width=stroke, stroke_fill=stroke_fill)
        x += f.getlength(w) + space


def text_line(line, box_w, max_h):
    """Render one headline line to its own RGBA layer."""
    txt = line["text"].upper()
    hl = [h.upper() for h in line.get("highlight", [])]
    style = line.get("style", "plain")
    accent = C[line.get("accent", "accent")]
    if style == "band":
        pad_x, pad_y = 34, 14
        size = fit_size(txt, box_w - pad_x * 2, max_h - pad_y * 2, start=240, stroke_ratio=0)
        f = font(size); l, t, r, b = f.getbbox(txt)
        lay = Image.new("RGBA", (r - l + pad_x * 2, b - t + pad_y * 2))
        d = ImageDraw.Draw(lay)
        d.rounded_rectangle((0, 0, lay.width - 1, lay.height - 1), 14, fill=C["navy"] + (255,))
        draw_words(d, (pad_x - l, pad_y - t), txt, size, hl, C["white"], accent, 0, None)
    else:
        sr = 0.07
        size = fit_size(txt, box_w, max_h, start=line.get("max_size", 220), stroke_ratio=sr)
        s = round(size * sr); f = font(size); l, t, r, b = f.getbbox(txt, stroke_width=s)
        lay = Image.new("RGBA", (r - l, b - t))
        draw_words(ImageDraw.Draw(lay), (-l, -t), txt, size, hl, C["white"], accent, s, C["navy_dark"])
    return drop_shadow(lay, offset=(5, 7), blur=8, opacity=0.55)


def headline(img, lines, box):
    x0, y0, x1, y1 = box
    words = sum(len(l["text"].split()) for l in lines)
    if words > MAX_WORDS:
        sys.exit(f"REFUSED: headline has {words} words; the limit is {MAX_WORDS}. Put the rest in the title.")
    weights = [l.get("weight", 1.0) for l in lines]
    gap = 12; avail = (y1 - y0) - gap * (len(lines) - 1)
    y = y0
    for line, wgt in zip(lines, weights):
        lay = text_line(line, x1 - x0, int(avail * wgt / sum(weights)))
        x = x0 + ((x1 - x0) - lay.width) // 2 if line.get("align", "center") == "center" else x0
        img.alpha_composite(lay, (int(x), int(y)))
        y += lay.height + gap
    return y


# ---------- elements ----------

def arrow(length, thick, color, angle):
    """Chunky arrow pointing right, rotated by angle (degrees, counter-clockwise)."""
    head = thick * 2.2
    lay = Image.new("RGBA", (int(length + 20), int(head + 20)))
    d = ImageDraw.Draw(lay); cy = lay.height / 2
    pts = [(10, cy - thick / 2), (10 + length - head, cy - thick / 2), (10 + length - head, cy - head / 2),
           (10 + length, cy), (10 + length - head, cy + head / 2), (10 + length - head, cy + thick / 2), (10, cy + thick / 2)]
    d.polygon(pts, fill=color + (255,), outline=C["white"] + (255,), width=6)
    return drop_shadow(lay.rotate(angle, expand=True, resample=Image.BICUBIC), blur=6)


def pill(text, size, bg, fg=None):
    f = font(size); l, t, r, b = f.getbbox(text); px, py = size // 2, size // 4
    lay = Image.new("RGBA", (r - l + px * 2, b - t + py * 2)); d = ImageDraw.Draw(lay)
    d.rounded_rectangle((0, 0, lay.width - 1, lay.height - 1), lay.height // 3, fill=bg + (255,), outline=C["white"] + (255,), width=4)
    d.text((px - l, py - t), text, font=f, fill=fg or C["white"])
    return lay


def el_question(img, spec, box):
    """Subject photo in a rounded frame with a red arrow pointing at it."""
    x0, y0, x1, y1 = box
    if spec.get("subject"):
        w = int((x1 - x0) * 0.78); h = int(min(y1 - y0, w * 0.62))
        ph = rounded(cover(Image.open(spec["subject"]), w, h), 26, border=8)
        img.alpha_composite(drop_shadow(ph), (x0 + 10, y1 - h - 10))
        a = arrow(200, 46, C["red"], 160)
        img.alpha_composite(a, (x1 - a.width + 20, y1 - h // 2 - a.height // 2 - 10))


def el_versus(img, spec, box):
    """Two labeled cards side by side (Zone A vs AE, NFIP vs private)."""
    x0, y0, x1, y1 = box; cards = spec["cards"][:2]; gap = 26
    cw = ((x1 - x0) - gap) // 2; ch = y1 - y0 - 20
    for i, c in enumerate(cards):
        cx = x0 + i * (cw + gap)
        card = Image.new("RGBA", (cw, ch))
        body = cover(Image.open(c["image"]), cw, ch) if c.get("image") else Image.new("RGB", (cw, ch), C["navy"])
        card.alpha_composite(rounded(body, 24, border=6), (0, 0))
        lab = pill(c["label"].upper(), fit_size(c["label"].upper(), cw - 80, 70, 64, 0), C["navy"])
        card.alpha_composite(lab, ((cw - lab.width) // 2, 18))
        if c.get("sub"):
            sub = pill(c["sub"].upper(), 30, C[c.get("sub_color", "red")])
            card.alpha_composite(sub, ((cw - sub.width) // 2, 18 + lab.height + 8))
        if c.get("price"):
            pc = C["accent"] if c.get("better") else C["white"]
            p = pill(c["price"], fit_size(c["price"], cw - 70, 80, 72, 0), C["navy_dark"], pc)
            card.alpha_composite(p, ((cw - p.width) // 2, ch - p.height - 22))
        img.alpha_composite(drop_shadow(card), (cx, y0 + 10))
    vs = text_line({"text": "VS", "max_size": 110}, 160, 110)
    img.alpha_composite(vs, (x0 + cw + gap // 2 - vs.width // 2, y0 + ch // 2 - vs.height // 2))


def el_result(img, spec, box):
    """Old price -> new price on one row. Red only for an increase (house rule)."""
    x0, y0, x1, y1 = box
    up = spec.get("direction", "up") == "up"
    col = C["red"] if up else C["accent"]
    bw = x1 - x0
    o = text_line({"text": spec["old"], "max_size": 110}, int(bw * 0.27), 110)
    d = ImageDraw.Draw(o)
    d.line((6, o.height * 0.62, o.width - 14, o.height * 0.38), fill=C["red"] + (255,), width=11)
    a = arrow(110, 34, col, 0)
    size = fit_size(spec["new"], bw - o.width - a.width, int((y1 - y0) * 0.9), 230, 0.07); s_ = round(size * 0.07)
    f = font(size); l, t, r, b = f.getbbox(spec["new"], stroke_width=s_)
    n = Image.new("RGBA", (r - l, b - t))
    ImageDraw.Draw(n).text((-l, -t), spec["new"], font=f, fill=col, stroke_width=s_, stroke_fill=C["white"])
    n = drop_shadow(n, blur=10)
    row_w = o.width + a.width + n.width; x = x1 - row_w; cy = (y0 + y1) // 2
    img.alpha_composite(o, (x, cy - o.height // 2)); x += o.width
    img.alpha_composite(a, (x, cy - a.height // 2)); x += a.width
    img.alpha_composite(n, (x, cy - n.height // 2))


ELEMENTS = {"question": el_question, "versus": el_versus, "result": el_result, "guide": lambda *a: None}


# ---------- build ----------

def build(spec):
    side = "left"  # Chris is always on the left: same spot in every thumbnail
    img = Image.new("RGBA", (W, H), C["navy"] + (255,))
    if spec.get("background"):
        bg = cover(Image.open(spec["background"]), W, H)
        if spec.get("background_blur", 3): bg = bg.filter(ImageFilter.GaussianBlur(spec.get("background_blur", 3)))
        img.paste(bg)
    # navy wash on the text side so white text always reads
    wash = Image.new("L", (W, H))
    for x in range(W):
        t = x / W if side == "left" else 1 - x / W
        wash.paste(int(70 + 120 * t), (x, 0, x + 1, H))
    img.alpha_composite(Image.composite(Image.new("RGBA", (W, H), C["navy_dark"] + (255,)), Image.new("RGBA", (W, H)), wash))

    text_x0 = 455 if spec.get("person") else 60
    text_box = (text_x0, 22, W - 28, 26 + int(H * spec.get("headline_share", 0.44)))
    if spec["layout"] == "guide":
        text_box = (text_x0, 40, W - 50, H - 80)
    bottom = headline(img, spec["headline"], text_box)
    el_box = (text_x0 + 30, max(bottom + 10, int(H * 0.48)), W - 40, H - 30)
    ELEMENTS[spec["layout"]](img, spec, el_box)

    if spec.get("person"):
        p = cutout(Image.open(spec["person"]).convert("RGBA"))
        target_h = int(H * spec.get("person_scale", 0.97))
        p = p.resize((int(p.width * target_h / p.height), target_h), Image.LANCZOS)
        if p.width > 560: p = p.resize((560, int(p.height * 560 / p.width)), Image.LANCZOS)
        st, pad = sticker(p)
        x = -pad + spec.get("person_x", 10)
        img.alpha_composite(st, (x, H - st.height + pad))

    if spec.get("logo"):
        lg = Image.open(spec["logo"]).convert("RGBA"); lg.thumbnail((150, 70))
        img.alpha_composite(lg, (20, 18))
    return img.convert("RGB")


def check_sheet(img, out):
    """Full size beside the sizes people really see it at, plus grayscale."""
    sizes = [(640, 360, "desktop home"), (320, 180, "phone feed"), (168, 94, "suggested sidebar")]
    sheet = Image.new("RGB", (1300, 420), (15, 15, 15)); d = ImageDraw.Draw(sheet); f = font(18)
    x = 10
    for w, h, label in sizes:
        sheet.paste(img.resize((w, h), Image.LANCZOS), (x, 30)); d.text((x, 6), f"{label} {w}x{h}", font=f, fill=(220, 220, 220)); x += w + 20
    g = ImageOps.grayscale(img.resize((320, 180))).convert("RGB")
    sheet.paste(g, (670, 230)); d.text((670, 206), "grayscale (contrast check)", font=f, fill=(220, 220, 220))
    sheet.save(out, quality=90)


def lint(spec):
    errs = []
    text = " ".join(l["text"] for l in spec["headline"]) + " " + json.dumps(spec.get("cards", ""))
    if re.search("[–—]", text): errs.append("em or en dash in on-screen text")
    for b in BRAND.get("banned_words", []) + spec.get("ban", []):
        if b.lower() in text.lower(): errs.append(f"banned word on screen: {b}")
    for ph in ("TITLE TEXT", "SUBTITLE", "LOREM"):
        if ph in text.upper(): errs.append(f"placeholder text: {ph}")
    if errs: sys.exit("REFUSED: " + "; ".join(errs))


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--cutout":
        cutout(Image.open(sys.argv[2])).save(sys.argv[3]); print(f"wrote {sys.argv[3]}"); return
    spec_path, out = sys.argv[1], sys.argv[2]
    spec = json.load(open(spec_path))
    base = os.path.dirname(os.path.abspath(spec_path))
    for k in ("background", "person", "subject", "logo"):
        if spec.get(k): spec[k] = os.path.join(base, spec[k])
    for c in spec.get("cards", []):
        if c.get("image"): c["image"] = os.path.join(base, c["image"])
    lint(spec)
    img = build(spec)
    img.save(out, quality=92, optimize=True)
    stem = os.path.splitext(out)[0]
    check_sheet(img, stem + "_check.jpg")
    kb = os.path.getsize(out) // 1024
    print(f"wrote {out} ({W}x{H}, {kb} KB{' - OVER 2 MB YouTube limit' if kb > 2048 else ''}) and {stem}_check.jpg")


if __name__ == "__main__":
    main()
