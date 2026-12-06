#!/usr/bin/env python3
"""Build Flood Insurance Guru captions from word timestamps.

ASS (burned in, Facebook / TikTok / Reels): 2-3 words per phrase, all caps,
Inter Black, white with a thick navy outline and shadow, the spoken word in
cyan, each phrase pops from 85% to 100% over 0.09 s.

SRT (YouTube upload): sentence-sized lines in normal case.

Usage:
  make_captions.py words.json out.ass --format 9x16|4x5|16x9 [--y PX] [--ban "A,B"]
  make_captions.py words.json out.srt --srt [--ban "A,B"]

words.json: [{"word": "This", "start": 0.12, "end": 0.30}, ...] on the EDITED
timeline (seconds).
"""
import argparse, json, re, sys

NAVY_OUTLINE = "&H00280F04"   # #040F28 as ASS &HAABBGGRR
WHITE = "&H00FFFFFF"
CYAN = "&H00DE9C00"           # #009CDE
SHADOW = "&H80000000"

FORMATS = {
    # play_res, font size, default caption centre y (under the video square)
    "9x16": ((1080, 1920), 96, 1540),   # under the square (y 380-1460), above the bottom 300px
    "4x5": ((1080, 1350), 78, 1180),    # captions over the bottom of the video
    "16x9": ((1920, 1080), 72, 960),    # landscape long-form: lower third, centred
}
MAX_WORDS, MAX_CHARS, MAX_GAP = 3, 18, 0.45
SENTENCE_END = re.compile(r"[.!?]$")


def ts_ass(t):
    cs = int(round(t * 100)); h, cs = divmod(cs, 360000); m, cs = divmod(cs, 6000); s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def ts_srt(t):
    ms = int(round(t * 1000)); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def clean(w):
    return w.replace("—", " ").replace("–", " ").strip()  # house rule: no em/en dashes


def phrases(words):
    """Group into 2-3 word phrases; break on punctuation, pauses and length."""
    out, cur = [], []
    for i, w in enumerate(words):
        if cur and (len(cur) >= MAX_WORDS
                    or w["start"] - cur[-1]["end"] > MAX_GAP
                    or len(" ".join(x["word"] for x in cur + [w])) > MAX_CHARS):
            out.append(cur); cur = []
        cur.append(w)
        if re.search(r"[.,!?;:]$", w["word"]):
            out.append(cur); cur = []
    if cur: out.append(cur)
    return out


def esc(s):
    return s.replace("\\", "").replace("{", "(").replace("}", ")")


def build_ass(words, fmt, y):
    (W, H), size, default_y = FORMATS[fmt]
    y = y or default_y
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Inter Black,{size},{WHITE},{WHITE},{NAVY_OUTLINE},{SHADOW},0,0,0,0,100,100,0,0,1,{round(size*0.11)},{round(size*0.06)},5,60,170,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    # centre horizontally inside the area left of the right-hand app buttons (170px)
    x = (W - 170) // 2 + 30 if fmt == "9x16" else W // 2
    lines = []
    groups = phrases(words)
    for gi, g in enumerate(groups):
        g_end = groups[gi + 1][0]["start"] if gi + 1 < len(groups) and groups[gi + 1][0]["start"] - g[-1]["end"] < MAX_GAP else g[-1]["end"] + 0.15
        for wi, w in enumerate(g):
            start = w["start"] if wi else g[0]["start"]
            end = g[wi + 1]["start"] if wi + 1 < len(g) else g_end
            pop = r"\fscx85\fscy85\t(0,90,\fscx100\fscy100)" if wi == 0 else ""
            text = " ".join(
                (f"{{\\c{CYAN}}}{esc(clean(x['word']).upper())}{{\\c{WHITE}}}" if j == wi else esc(clean(x["word"]).upper()))
                for j, x in enumerate(g))
            lines.append(f"Dialogue: 0,{ts_ass(start)},{ts_ass(end)},Cap,,0,0,0,,{{\\an5\\pos({x},{y}){pop}}}{text}")
    return head + "\n".join(lines) + "\n"


def build_srt(words):
    cues, cur = [], []
    for w in words:
        if cur and (w["start"] - cur[-1]["end"] > 0.8 or len(" ".join(x["word"] for x in cur)) > 70):
            cues.append(cur); cur = []
        cur.append(w)
        if SENTENCE_END.search(w["word"]) and len(cur) >= 4:
            cues.append(cur); cur = []
    if cur: cues.append(cur)
    out = []
    for i, c in enumerate(cues, 1):
        text = " ".join(clean(x["word"]) for x in c)
        if len(text) > 42:  # two lines max
            words_ = text.split(); half = len(text) // 2; acc = 0
            for k, ww in enumerate(words_):
                acc += len(ww) + 1
                if acc >= half: text = " ".join(words_[:k + 1]) + "\n" + " ".join(words_[k + 1:]); break
        out.append(f"{i}\n{ts_srt(c[0]['start'])} --> {ts_srt(c[-1]['end'])}\n{text}\n")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("words"); ap.add_argument("out")
    ap.add_argument("--format", choices=FORMATS, default="9x16")
    ap.add_argument("--srt", action="store_true")
    ap.add_argument("--y", type=int, help="caption centre y in pixels")
    ap.add_argument("--ban", default="", help="comma-separated words that must never appear (carrier names)")
    a = ap.parse_args()
    words = json.load(open(a.words))
    words = [w for w in words if clean(w["word"])]
    banned = [b.strip().lower() for b in a.ban.split(",") if b.strip()]
    hits = sorted({w["word"] for w in words for b in banned if b in w["word"].lower()})
    if hits:
        sys.exit(f"REFUSED: banned words in transcript: {', '.join(hits)}. Remove or replace them in {a.words}.")
    data = build_srt(words) if a.srt else build_ass(words, a.format, a.y)
    open(a.out, "w").write(data)
    print(f"wrote {a.out} ({len(words)} words)")


if __name__ == "__main__":
    main()
