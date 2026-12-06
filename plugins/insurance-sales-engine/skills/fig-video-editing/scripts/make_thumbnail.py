#!/usr/bin/env python3
"""Flood Insurance Guru thumbnail builder (v2).

One system for every thumbnail, modeled on what converts in the insurance
and real estate niche (see references/thumbnails.md):
  - Chris as a big headshot on the left, shoulders running off the bottom,
    a soft natural shadow (no outline).
  - 2 to 5 huge words in Inter Black: white with a thick dark outline, the key
    word in yellow, a loss word in red. Line breaks are chosen automatically
    to make the words as big as possible.
  - The real scene, full frame and sharp, with marks drawn on it (red circle
    on the house, yellow zone boundary line, arrow).
  - Optional proof element: two-sided versus split, or old price -> new price.
Text is always drawn here, never by an image model, so it is spelled exactly.

Usage:
  make_thumbnail.py spec.json out.jpg            # 1280x720 JPG + out_check.jpg
  make_thumbnail.py --cutout photo.jpg pose.png       # cut Chris out of any photo or video frame
  make_thumbnail.py --pose-cutout photo.jpg pose.png  # pose library photo (crops bars, sharpens)
"""
import itertools, json, os, re, sys
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
BRAND = json.load(open(os.path.join(HERE, "..", "references", "thumbnail-brand.json")))
W, H = 1280, 720
C = {k: tuple(int(v.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)) for k, v in BRAND["colors"].items()}
FONT = BRAND["font"]
MAX_WORDS = BRAND["max_headline_words"]
POSES = json.load(open(os.path.join(HERE, "..", "references", "thumbnail-poses.json")))["poses"]
TIMESTAMP_BOX = (W - 150, H - 60, W, H)  # YouTube draws the duration here


def font(size):
    return ImageFont.truetype(FONT, size)


# ---------- images ----------

def cover(img, w, h, centering=(0.5, 0.5)):
    return ImageOps.fit(img.convert("RGB"), (w, h), Image.LANCZOS, centering=centering)


def pop(img, amount=1.0):
    """Thumbnail grade: a little more color and contrast than the raw photo."""
    img = ImageEnhance.Color(img).enhance(1 + 0.18 * amount)
    return ImageEnhance.Contrast(img).enhance(1 + 0.10 * amount)


def punch(img):
    """Loud grade for scroll-stopping thumbnails: strong color and contrast, darker edges."""
    img = ImageEnhance.Color(img).enhance(1.45)
    img = ImageEnhance.Contrast(img).enhance(1.22)
    img = ImageEnhance.Sharpness(img).enhance(1.4)
    vig = Image.new("L", img.size, 0)
    ImageDraw.Draw(vig).ellipse((-img.width * 0.15, -img.height * 0.25, img.width * 1.15, img.height * 1.25), fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(img.width * 0.08))
    dark = ImageEnhance.Brightness(img).enhance(0.45)
    return Image.composite(img, dark, vig)


def lift(img, region, gamma=1.45, gain=1.06):
    """Brighten one side (where Chris is) with a gamma curve, which opens up the shadows
    and dark polo without blowing out his face. region = right edge of the lift as a share
    of the width; it fades out over the next 15%."""
    lut = [min(255, int(255 * ((i / 255) ** (1 / gamma)) * gain)) for i in range(256)]
    bright = img.convert("RGB").point(lut * 3)
    m = Image.new("L", (1, 1)).resize(img.size)
    x1 = int(img.width * region); fade = int(img.width * 0.15)
    grad = Image.new("L", (img.width, 1))
    for x in range(img.width):
        grad.putpixel((x, 0), 255 if x <= x1 else max(0, int(255 * (1 - (x - x1) / fade))))
    m = grad.resize(img.size)
    return Image.composite(bright, img.convert("RGB"), m)


def zoom_crop(img, zoom, center):
    """Crop in on the subject (center = fractions of the source) so it reads big at phone size."""
    w, h = img.size; cw, ch = w / zoom, h / zoom
    cx = min(max(center[0] * w, cw / 2), w - cw / 2); cy = min(max(center[1] * h, ch / 2), h - ch / 2)
    return img.crop((int(cx - cw / 2), int(cy - ch / 2), int(cx + cw / 2), int(cy + ch / 2)))


def cutout(img):
    """RGBA with the background removed (no-op if already transparent)."""
    if img.mode == "RGBA" and img.getextrema()[3][0] < 250:
        return img
    from rembg import remove, new_session  # only when needed
    out = remove(img.convert("RGB"), session=new_session("u2net_human_seg"))
    bbox = out.getchannel("A").point(lambda a: 255 if a > 20 else 0).getbbox()
    return out.crop(bbox) if bbox else out


def pose_cutout(photo):
    """Cutout for the pose library: drop black side bars, sharpen, remove background."""
    im = Image.open(photo).convert("RGB")
    bbox = im.convert("L").point(lambda v: 255 if v > 12 else 0).getbbox()
    if bbox: im = im.crop(bbox)
    im = im.filter(ImageFilter.UnsharpMask(radius=3, percent=90, threshold=2))
    return cutout(im)


def sticker(person, edge=0):
    """Natural look by default: a soft shadow behind him, no outline.
    edge > 0 adds a white sticker outline (off by default; Chris finds it looks fake)."""
    pad = 40
    canvas = Image.new("RGBA", (person.width + pad * 2, person.height + pad * 2))
    a = Image.new("L", canvas.size); a.paste(person.getchannel("A"), (pad, pad))
    base = a.filter(ImageFilter.MaxFilter(edge * 2 + 1)) if edge else a
    shadow = base.filter(ImageFilter.GaussianBlur(22)).point(lambda v: int(v * 0.55))
    canvas.paste((0, 0, 0, 255), (10, 6), shadow)
    if edge:
        canvas.paste(C["white"] + (255,), (0, 0), base)
    canvas.alpha_composite(person, (pad, pad))
    return canvas, pad


def rounded(img, radius, border=0):
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius, fill=255)
    out = Image.new("RGBA", img.size); out.paste(img.convert("RGB"), (0, 0), mask)
    if border:
        ImageDraw.Draw(out).rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius, outline=C["white"] + (255,), width=border)
    return out


def drop_shadow(layer, offset=(6, 8), blur=10, opacity=0.65):
    sh = Image.new("RGBA", layer.size)
    sh.paste((0, 0, 0, int(255 * opacity)), (0, 0), layer.getchannel("A"))
    out = Image.new("RGBA", (layer.width + abs(offset[0]) + blur * 2, layer.height + abs(offset[1]) + blur * 2))
    out.alpha_composite(sh.filter(ImageFilter.GaussianBlur(blur)), (blur + offset[0], blur + offset[1]))
    out.alpha_composite(layer, (blur, blur))
    return out


# ---------- headline ----------

def color_for(word, highlight):
    """highlight: list of words (yellow) or {word: color_name}."""
    w = word.upper()
    if isinstance(highlight, dict):
        for k, v in highlight.items():
            if k.upper() == w: return C[v]
        return C["white"]
    return C["accent"] if w in [h.upper() for h in highlight] else C["white"]


def splits(words, max_lines=3):
    n = len(words)
    for k in range(1, min(max_lines, n) + 1):
        for cuts in itertools.combinations(range(1, n), k - 1):
            b = (0,) + cuts + (n,)
            yield [" ".join(words[b[i]:b[i + 1]]) for i in range(k)]


STROKE = 0.085   # outline thickness as a share of font size
LEADING = 0.94   # line height as a share of font size


SMALL = {"IS", "A", "AN", "OR", "THE", "TO", "OF", "IN", "ON", "AND", "FOR", "MY", "YOUR", "VS"}


def best_layout(text, box_w, box_h, max_lines=3, start=260):
    """Choose line breaks: as big as possible, then balanced, never a lone small word."""
    if "|" in text:  # manual line breaks
        forced = [[l.strip().upper() for l in text.split("|")]]
    else:
        forced = None
    words = text.upper().replace("|", " ").split()
    cands = []
    for lines in forced or splits(words, max_lines):
        lo, hi = 20, start
        while lo < hi:  # binary search the largest size that fits
            mid = (lo + hi + 1) // 2; f = font(mid); s = round(mid * STROKE)
            wmax = max(f.getbbox(l, stroke_width=s)[2] - f.getbbox(l, stroke_width=s)[0] for l in lines)
            if wmax <= box_w and mid * LEADING * len(lines) + s * 2 <= box_h: lo = mid
            else: hi = mid - 1
        f = font(lo); widths = [f.getlength(l) for l in lines]
        balance = min(widths) / max(widths)
        dangling = any(l.split()[-1] in SMALL or l in SMALL for l in lines[:-1]) or lines[-1] in SMALL
        cands.append((lo, balance, dangling, lines))
    top = max(c[0] for c in cands)
    ok = [c for c in cands if c[0] >= top * 0.88 and not c[2]] or [c for c in cands if c[0] >= top * 0.88] or cands
    best = max(ok, key=lambda c: c[0] * (0.75 + 0.25 * c[1]))
    return best[3], best[0]


def headline_text(spec):
    h = spec["headline"]
    return " ".join(l["text"] for l in h) if isinstance(h, list) else h


def render_headline(spec, box, align="center"):
    x0, y0, x1, y1 = box
    text = headline_text(spec)
    hl = spec.get("highlight", [])
    lines, size = best_layout(text, x1 - x0, y1 - y0, spec.get("headline_lines", 3))
    f = font(size); s = round(size * STROKE); lh = size * LEADING
    lay = Image.new("RGBA", (x1 - x0, int(lh * len(lines) + s * 2 + 10)))
    d = ImageDraw.Draw(lay)
    for i, line in enumerate(lines):
        lw = f.getlength(line) + s * 2
        x = (lay.width - lw) / 2 if align == "center" else 0
        y = i * lh
        boxed = spec.get("box_words", {})
        for w in line.split(" "):
            asc = f.getbbox(line)[1]
            if w in boxed:   # solid color block behind the word, white letters
                l, t, r, b = f.getbbox(w)
                pad = int(size * 0.10)
                d.rounded_rectangle((x + s + l - pad, y + s + t - asc - pad * 0.7, x + s + r + pad, y + s + b - asc + pad * 0.7),
                                    int(size * 0.12), fill=C[boxed[w]] + (255,), outline=C["white"] + (255,), width=max(4, s // 2))
                d.text((x + s, y - asc + s), w, font=f, fill=C["white"] if boxed[w] != "accent" else C["navy_dark"])
            else:
                d.text((x + s, y - asc + s), w, font=f, fill=color_for(w, hl), stroke_width=s, stroke_fill=C["navy_dark"])
            x += f.getlength(w + " ")
    lay = drop_shadow(lay, offset=(4, 7), blur=9, opacity=0.7)
    return lay, lines, size


# ---------- marks on the scene ----------

def annotate(img, marks):
    """Red circle on the house, yellow boundary line, arrow. Coordinates in 1280x720 space."""
    over = Image.new("RGBA", img.size); d = ImageDraw.Draw(over)
    for m in marks:
        col = C[m.get("color", "red" if m["type"] in ("circle", "arrow", "x", "stamp") else "accent")] + (255,)
        wdt = m.get("width", 12)
        if m["type"] == "circle":
            (cx, cy), r = m["at"], m.get("r", 90)
            ry = m.get("ry", int(r * 0.75))
            for dw, c in ((wdt + 8, C["white"] + (255,)), (wdt, col)):
                d.ellipse((cx - r, cy - ry, cx + r, cy + ry), outline=c, width=dw)
        elif m["type"] == "x":                     # "not covered" cross over an item
            (cx, cy), r = m["at"], m.get("r", 60)
            for dw, c in ((wdt * 2 + 10, C["white"] + (255,)), (wdt * 2, col)):
                d.line((cx - r, cy - r, cx + r, cy + r), fill=c, width=dw)
                d.line((cx - r, cy + r, cx + r, cy - r), fill=c, width=dw)
        elif m["type"] == "line":
            pts = [tuple(p) for p in m["points"]]
            if m.get("dashed"):
                (ax, ay), (bx, by) = pts[0], pts[-1]
                import math
                L = math.hypot(bx - ax, by - ay); dash = m.get("dash", 34)
                for k in range(0, int(L), dash * 2):
                    t0, t1 = k / L, min(1, (k + dash) / L)
                    seg = [(ax + (bx - ax) * t0, ay + (by - ay) * t0), (ax + (bx - ax) * t1, ay + (by - ay) * t1)]
                    d.line(seg, fill=(0, 0, 0, 160), width=wdt + 8); d.line(seg, fill=col, width=wdt)
            else:
                d.line(pts, fill=(0, 0, 0, 140), width=wdt + 8, joint="curve")
                d.line(pts, fill=col, width=wdt, joint="curve")
        elif m["type"] == "stamp":                 # rubber stamp, e.g. DENIED, tilted
            f = font(m.get("size", 90)); l, t, r, b = f.getbbox(m["text"]); pad = int(m.get("size", 90) * 0.28)
            st = Image.new("RGBA", (r - l + pad * 2, b - t + pad * 2)); sd = ImageDraw.Draw(st)
            bw = max(8, m.get("size", 90) // 10)
            sd.rounded_rectangle((bw // 2, bw // 2, st.width - bw // 2, st.height - bw // 2), pad // 2, fill=(255, 255, 255, 215), outline=col, width=bw)
            sd.text((pad - l, pad - t), m["text"], font=f, fill=col)
            st = st.rotate(m.get("angle", 12), expand=True, resample=Image.BICUBIC)
            over.alpha_composite(st, (int(m["at"][0] - st.width / 2), int(m["at"][1] - st.height / 2)))
        elif m["type"] == "tag":                   # text label on the scene, e.g. "BFE" on the line
            tg = pill(m["text"], m.get("size", 44), C[m.get("color", "accent")], fg=C[m.get("fg", "navy_dark")])
            over.alpha_composite(tg, (int(m["at"][0]), int(m["at"][1])))
        elif m["type"] == "arrow":
            (fx, fy), (tx, ty) = m["from"], m["to"]
            import math
            ang = math.atan2(ty - fy, tx - fx); hl = m.get("head", 70)
            base = (tx - hl * math.cos(ang), ty - hl * math.sin(ang))
            left = (base[0] + hl * 0.6 * math.sin(ang), base[1] - hl * 0.6 * math.cos(ang))
            right = (base[0] - hl * 0.6 * math.sin(ang), base[1] + hl * 0.6 * math.cos(ang))
            d.line((fx, fy, base[0], base[1]), fill=C["white"] + (255,), width=wdt * 2 + 12)
            d.polygon([(tx, ty), left, right], fill=C["white"] + (255,))
            d.line((fx, fy, base[0], base[1]), fill=col, width=wdt * 2)
            d.polygon([(tx - 6 * math.cos(ang), ty - 6 * math.sin(ang)), left, right], fill=col)
    img.alpha_composite(drop_shadow(over, offset=(3, 4), blur=5, opacity=0.4), (-5, -5))


# ---------- proof elements ----------

def pill(text, size, bg, fg=None, border=4):
    f = font(size); l, t, r, b = f.getbbox(text); px, py = int(size * 0.45), int(size * 0.22)
    lay = Image.new("RGBA", (r - l + px * 2, b - t + py * 2)); d = ImageDraw.Draw(lay)
    d.rounded_rectangle((0, 0, lay.width - 1, lay.height - 1), int(lay.height * 0.3), fill=bg + (255,), outline=C["white"] + (255,), width=border)
    d.text((px - l, py - t), text, font=f, fill=fg or C["white"])
    return lay


def versus_background(spec):
    """Two scenes split by a jagged white tear (left = option A, right = option B)."""
    left = pop(cover(Image.open(spec["background"]), W, H))
    right = pop(cover(Image.open(spec["background_right"]), W, H))
    split = spec.get("split_x", 930)
    pts = [(split + (28 if i % 2 else -28) + (i * 7) % 20, int(i * H / 14)) for i in range(15)]
    mask = Image.new("L", (W, H), 0); ImageDraw.Draw(mask).polygon(pts + [(W, H), (W, 0)], fill=255)
    out = left.copy(); out.paste(right, (0, 0), mask)
    ImageDraw.Draw(out).line(pts, fill=C["white"], width=10, joint="curve")
    return out.convert("RGBA")


def el_versus(img, spec, text_bottom):
    split = spec.get("split_x", 930)
    for i, lab in enumerate(spec["labels"][:2]):
        p = pill(lab["text"].upper(), lab.get("size", 54), C[lab.get("color", "navy")])
        cx = (spec.get("label_left_x", (spec["_content_x0"] + split) // 2) if i == 0 else (split + W) // 2)
        y = spec.get("label_y", max(text_bottom + 10, 330))
        img.alpha_composite(drop_shadow(p), (int(cx - p.width / 2), y))


def el_result(img, spec, text_bottom):
    """Old price crossed out on top, new price big underneath.
    Red only for an increase; a saving is yellow (house rule)."""
    up = spec.get("direction", "up") == "up"
    col = C["red"] if up else C["accent"]
    x0, x1 = spec.get("x0", spec["_content_x0"]), W - 40
    y0 = max(text_bottom, spec.get("y0", 360)); y1 = H - 30
    o_size = 80; f = font(o_size); s = round(o_size * STROKE)
    ob = f.getbbox(spec["old"], stroke_width=s)
    o = Image.new("RGBA", (ob[2] - ob[0] + 10, ob[3] - ob[1] + 10)); d = ImageDraw.Draw(o)
    d.text((-ob[0] + 5, -ob[1] + 5), spec["old"], font=f, fill=C["white"], stroke_width=s, stroke_fill=C["navy_dark"])
    d.line((4, o.height * 0.68, o.width - 4, o.height * 0.32), fill=C["red"] + (255,), width=12)
    avail_h = (y1 - y0) - o.height + 10
    n_size = 300
    while n_size > 40:
        f2 = font(n_size); s2 = round(n_size * STROKE); nb = f2.getbbox(spec["new"], stroke_width=s2)
        if nb[2] - nb[0] <= x1 - x0 and nb[3] - nb[1] <= avail_h: break
        n_size -= 4
    n = Image.new("RGBA", (nb[2] - nb[0] + 10, nb[3] - nb[1] + 10))
    ImageDraw.Draw(n).text((-nb[0] + 5, -nb[1] + 5), spec["new"], font=f2, fill=col, stroke_width=s2, stroke_fill=C["white"])
    nx = x1 - n.width; ny = y1 - n.height
    ox = nx; oy = ny - o.height + 4
    img.alpha_composite(drop_shadow(o), (ox - 10, oy - 10))
    annotate(img, [{"type": "arrow", "from": [ox + o.width + 20, oy + o.height // 2],
                    "to": [ox + o.width + 110, oy + o.height // 2 + 45], "head": 42, "width": 8,
                    "color": "red" if up else "accent"}])
    img.alpha_composite(drop_shadow(n, blur=12), (nx - 12, ny - 12))


def el_inset(img, spec, text_bottom):
    """A proof photo (policy page, FEMA map, flooded house) in a tilted white frame."""
    w = spec.get("inset_width", 420)
    ph = Image.open(spec["inset"]); h = int(w * ph.height / ph.width)
    fr = rounded(pop(cover(ph, w, h)), 18, border=10).rotate(spec.get("inset_tilt", -4), expand=True, resample=Image.BICUBIC)
    x = spec.get("inset_x", W - fr.width - 40); y = spec.get("inset_y", max(text_bottom + 10, H - fr.height - 40))
    img.alpha_composite(drop_shadow(fr, blur=14), (x, y))


# ---------- build ----------

def el_items(img, spec, text_bottom):
    """A row of tiles, each a cut-out item with a big red X: what the policy won't pay for."""
    items = spec["items"]
    x0 = spec.get("items_x0", spec.get("text_x0", spec["_content_x0"])); x1 = W - 16
    gap = 14; n = len(items)
    tw = (x1 - x0 - gap * (n - 1)) / n
    th = min(spec.get("items_h", 200), H - 18 - (text_bottom + 8))
    y0 = H - 18 - th
    for i, it in enumerate(items):
        tx = int(x0 + i * (tw + gap))
        tile = Image.new("RGBA", (int(tw), int(th)))
        ImageDraw.Draw(tile).rounded_rectangle((0, 0, tile.width - 1, tile.height - 1), 18,
                                               fill=(255, 255, 255, 235), outline=C["white"] + (255,), width=5)
        ob = Image.open(it).convert("RGBA")
        bb = ob.getchannel("A").point(lambda v: 255 if v > 40 else 0).getbbox()
        if bb: ob = ob.crop(bb)
        k = min(tile.width * 0.88 / ob.width, tile.height * 0.84 / ob.height)
        ob = ob.resize((max(1, int(ob.width * k)), max(1, int(ob.height * k))), Image.LANCZOS)
        ob = ImageEnhance.Contrast(ImageEnhance.Color(ob).enhance(1.2)).enhance(1.1)
        tile.alpha_composite(ob, ((tile.width - ob.width) // 2, (tile.height - ob.height) // 2))
        img.alpha_composite(drop_shadow(tile, offset=(6, 8), blur=10, opacity=0.7), (tx - 5, y0 - 5))
        r = int(th * 0.27)
        annotate(img, [{"type": "x", "at": [tx + tile.width - r + 8, y0 + th - r + 8], "r": r, "width": max(10, r // 4)}])


def build(spec):
    if spec.get("background_right"):
        img = versus_background(spec)
    elif spec.get("background"):
        bg = Image.open(spec["background"]).convert("RGB")
        if spec.get("background_zoom"):
            bg = zoom_crop(bg, spec["background_zoom"], spec.get("zoom_center", (0.5, 0.5)))
        bg = cover(bg, W, H, tuple(spec.get("background_focus", (0.5, 0.5))))
        if spec.get("lift"):
            bg = lift(bg, spec.get("lift_region", 0.5), spec.get("lift", 1.45))
        img = (punch(bg) if spec.get("grade") == "punch" else pop(bg)).convert("RGBA")
        if spec.get("background_blur"): img = img.filter(ImageFilter.GaussianBlur(spec["background_blur"]))
    else:
        img = Image.new("RGBA", (W, H), C["navy"] + (255,))

    # dark fade only where the words sit, so the scene stays bright and sharp
    pos = spec.get("headline_position", "top")
    fade = Image.new("L", (1, H))
    for y in range(H):
        t = (1 - y / (H * 0.62)) if pos == "top" else (y - H * 0.45) / (H * 0.55)
        fade.putpixel((0, y), int(175 * max(0.0, min(1.0, t)) ** 1.4))
    img.alpha_composite(Image.composite(Image.new("RGBA", (W, H), C["navy_dark"] + (255,)), Image.new("RGBA", (W, H)), fade.resize((W, H))))

    annotate(img, spec.get("marks", []))

    has_person = bool(spec.get("person"))
    if has_person and (spec.get("face") or spec.get("pose") in POSES):
        person_right = int(W * spec.get("face_x", 0.19) + H * spec.get("face_size", 0.33) * 0.95)
    else:
        person_right = spec.get("person_x", -10) + int(W * spec.get("person_width", 0.46)) if has_person else 40
    spec["_content_x0"] = person_right + 15
    if pos == "top":
        box = (spec.get("text_x0", max(440, person_right - 40) if has_person else 50), 18, W - 30, int(H * spec.get("headline_share", 0.5)))
    else:
        box = (spec.get("text_x0", 40), int(H * (1 - spec.get("headline_share", 0.34))), W - 40, H - 22)
    lay, lines, size = render_headline(spec, box)
    text_bottom = box[1] + lay.height - 20

    if has_person:
        p = cutout(Image.open(spec["person"]).convert("RGBA"))
        face = spec.get("face") or POSES.get(spec.get("pose", ""), {}).get("face")
        if face:
            # same head size in every thumbnail: face box = face_size of the frame height,
            # face centred at (face_x, face_y); arms and shoulders run off the edges
            fx, fy, fs = face
            k = H * spec.get("face_size", 0.33) / fs
            p = p.resize((int(p.width * k), int(p.height * k)), Image.LANCZOS)
            st, pad = sticker(p, spec.get("outline", 0))
            px = int(W * spec.get("face_x", 0.19) - (fx + fs / 2) * k) - pad
            py = int(H * spec.get("face_y", 0.36) - (fy + fs / 2) * k) - pad
        else:
            tw = int(W * spec.get("person_width", 0.46))
            p = p.resize((tw, int(p.height * tw / p.width)), Image.LANCZOS)
            st, pad = sticker(p, spec.get("outline", 0))
            px, py = spec.get("person_x", -10) - pad, spec.get("person_top", 30) - pad
        # the photo's bottom edge must never show: push him down until his body runs off the frame
        body_bottom = py + pad + p.height
        if body_bottom < H + 4:
            py += H + 4 - body_bottom
        if spec.get("backlight"):
            # soft light behind his head (not an outline): lifts him off the scene
            gl = Image.new("L", (W, H), 0); r = int(H * 0.42)
            gx, gy = int(W * spec.get("face_x", 0.19)), int(H * spec.get("face_y", 0.36))
            ImageDraw.Draw(gl).ellipse((gx - r, gy - r, gx + r, gy + r), fill=int(255 * spec.get("backlight_strength", 0.55)))
            gl = gl.filter(ImageFilter.GaussianBlur(r * 0.45))
            col = C.get(spec.get("backlight_color", "white"), C["white"])
            img.alpha_composite(Image.composite(Image.new("RGBA", (W, H), col + (255,)), Image.new("RGBA", (W, H)), gl))
        if spec.get("person_pop"):
            rgb = ImageEnhance.Contrast(ImageEnhance.Color(st.convert("RGB")).enhance(1.15)).enhance(1.12)
            rgb = rgb.convert("RGBA"); rgb.putalpha(st.getchannel("A")); st = rgb
        img.alpha_composite(st, (px, py))

    # proof elements and headline go over him, so an elbow or finger never hides them
    if spec.get("labels"): el_versus(img, spec, text_bottom)
    if spec.get("old"): el_result(img, spec, text_bottom)
    if spec.get("inset"): el_inset(img, spec, text_bottom)
    if spec.get("items"): el_items(img, spec, text_bottom)

    # headline last so it is never hidden; at the bottom it may run over his chest
    img.alpha_composite(lay, (box[0] - 9, box[1] - 9))

    if spec.get("logo"):
        lg = Image.open(spec["logo"]).convert("RGBA"); lg.thumbnail((140, 64))
        img.alpha_composite(lg, (W - lg.width - 20, 18) if pos == "bottom" else (20, H - lg.height - 18))
    return img.convert("RGB"), lines, size


def check_sheet(img, out):
    """Full size beside the sizes people really see, plus grayscale."""
    sizes = [(640, 360, "desktop home"), (320, 180, "phone feed"), (168, 94, "suggested sidebar")]
    sheet = Image.new("RGB", (1300, 420), (15, 15, 15)); d = ImageDraw.Draw(sheet); f = ImageFont.truetype(FONT, 18)
    x = 10
    for w, h, label in sizes:
        sheet.paste(img.resize((w, h), Image.LANCZOS), (x, 30)); d.text((x, 6), f"{label} {w}x{h}", font=f, fill=(220, 220, 220)); x += w + 20
    sheet.paste(ImageOps.grayscale(img.resize((320, 180))).convert("RGB"), (670, 230))
    d.text((670, 206), "grayscale (contrast check)", font=f, fill=(220, 220, 220))
    sheet.save(out, quality=90)


def lint(spec):
    text = headline_text(spec).replace("|", " ")
    extra = " ".join([l.get("text", "") for l in spec.get("labels", [])] + [spec.get("old", ""), spec.get("new", "")])
    errs = []
    n = len(text.split())
    if n > MAX_WORDS: errs.append(f"headline has {n} words; the limit is {MAX_WORDS} (put the rest in the title)")
    allt = text + " " + extra
    if re.search("[–—]", allt): errs.append("em or en dash in on-screen text")
    for b in BRAND.get("banned_words", []) + spec.get("ban", []):
        if b.lower() in allt.lower(): errs.append(f"banned word on screen: {b}")
    for ph in ("TITLE TEXT", "SUBTITLE", "LOREM"):
        if ph in allt.upper(): errs.append(f"placeholder text: {ph}")
    if errs: sys.exit("REFUSED: " + "; ".join(errs))


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--pose-cutout":
        pose_cutout(sys.argv[2]).save(sys.argv[3]); print(f"wrote {sys.argv[3]}"); return
    if len(sys.argv) == 4 and sys.argv[1] == "--cutout":
        cutout(Image.open(sys.argv[2])).save(sys.argv[3]); print(f"wrote {sys.argv[3]}"); return
    spec_path, out = sys.argv[1], sys.argv[2]
    spec = json.load(open(spec_path))
    base = os.path.dirname(os.path.abspath(spec_path))
    for k in ("background", "background_right", "person", "inset", "logo"):
        if spec.get(k): spec[k] = os.path.join(base, spec[k])
    spec["items"] = [os.path.join(base, i) for i in spec.get("items", [])]
    lint(spec)
    img, lines, size = build(spec)
    img.save(out, quality=92, optimize=True)
    stem = os.path.splitext(out)[0]; check_sheet(img, stem + "_check.jpg")
    kb = os.path.getsize(out) // 1024
    print(f"wrote {out} (headline {' / '.join(lines)} at {size}px, {kb} KB{' OVER 2 MB' if kb > 2048 else ''}) and {stem}_check.jpg")


if __name__ == "__main__":
    main()
