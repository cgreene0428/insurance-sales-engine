#!/usr/bin/env bash
# Report true orientation, HDR status, fps and duration of a raw file.
# Usage: probe.sh <video>
set -euo pipefail
f="$1"
j=$(ffprobe -v error -select_streams v:0 -show_streams -show_format -of json "$f")
python3 - "$j" <<'PY'
import json, sys
d = json.loads(sys.argv[1]); s = d["streams"][0]
w, h = s["width"], s["height"]
rot = 0
for sd in s.get("side_data_list", []):
    if "rotation" in sd: rot = int(sd["rotation"])
if "rotate" in s.get("tags", {}): rot = -int(s["tags"]["rotate"])
dw, dh = (h, w) if abs(rot) % 180 == 90 else (w, h)
trc = s.get("color_transfer", "unknown"); prim = s.get("color_primaries", "unknown")
hdr = trc in ("arib-std-b67", "smpte2084")
num, den = map(int, s.get("avg_frame_rate", "0/1").split("/"))
print(f"stored:      {w}x{h}, rotation {rot}")
print(f"displayed:   {dw}x{dh} ({'landscape' if dw > dh else 'portrait' if dh > dw else 'square'})")
print(f"color:       transfer={trc} primaries={prim} pix_fmt={s.get('pix_fmt')}")
print(f"HDR:         {'YES (' + ('HLG' if trc == 'arib-std-b67' else 'PQ') + ') - normalize.sh will tone-map to SDR bt709' if hdr else 'no'}")
print(f"fps:         {num/den if den else 0:.3f}")
print(f"duration:    {float(d['format']['duration']):.2f} s")
PY
