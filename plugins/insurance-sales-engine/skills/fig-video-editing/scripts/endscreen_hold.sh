#!/usr/bin/env bash
# Hold the outro's last full frame (before its fade to black) so the end screen
# lasts at least MIN seconds, then fade out over 0.5 s. Audio is padded with silence.
# Usage: endscreen_hold.sh <outro> <out.mp4> [min_seconds=7] [end_screen_start]
#   end_screen_start: when the subscribe screen is fully on (seconds into the outro).
#                     If omitted, the end screen is assumed to start at 0.
set -euo pipefail
in="$1"; out="$2"; min="${3:-7}"; es="${4:-0}"
dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$in")
# First black frame of the trailing fade = the cut point.
fade=$(ffmpeg -hide_banner -i "$in" -vf "blackdetect=d=0.1:pix_th=0.10" -an -f null - 2>&1 \
  | grep -o 'black_start:[0-9.]*' | tail -1 | cut -d: -f2 || true)
if [[ -n "${fade:-}" ]] && awk -v f="$fade" -v d="$dur" 'BEGIN{exit !(d-f<3)}'; then
  # back off a little to land before the fade starts darkening
  cut=$(awk -v f="$fade" 'BEGIN{c=f-0.5; if(c<0)c=0; printf "%.3f", c}')
  echo "fade to black detected at ${fade}s, cutting at ${cut}s"
else
  cut="$dur"; echo "no trailing fade found, holding the final frame"
fi
shown=$(awk -v c="$cut" -v e="$es" 'BEGIN{printf "%.3f", c-e}')
hold=$(awk -v m="$min" -v s="$shown" 'BEGIN{h=m+0.5-s; if(h<0.5)h=0.5; printf "%.3f", h}')
total=$(awk -v c="$cut" -v h="$hold" 'BEGIN{printf "%.3f", c+h}')
fo=$(awk -v t="$total" 'BEGIN{printf "%.3f", t-0.5}')
ffmpeg -hide_banner -loglevel error -y -i "$in" -filter_complex \
  "[0:v]trim=0:${cut},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration=${hold},fade=t=out:st=${fo}:d=0.5[v];
   [0:a]atrim=0:${cut},asetpts=PTS-STARTPTS,apad,atrim=0:${total},afade=t=out:st=${fo}:d=0.5[a]" \
  -map "[v]" -map "[a]" -c:v libx264 -crf 18 -pix_fmt yuv420p -c:a aac -b:a 192k "$out"
echo "end screen visible for $(awk -v t="$total" -v e="$es" 'BEGIN{printf "%.1f", t-0.5-e}') s (min ${min}); wrote $out (${total}s)"
