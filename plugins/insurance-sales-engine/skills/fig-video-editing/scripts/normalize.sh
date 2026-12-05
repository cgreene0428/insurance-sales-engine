#!/usr/bin/env bash
# Rotate per metadata, tone-map HDR (HLG/PQ, bt2020) to SDR bt709, conform to
# 30 fps H.264 + AAC. Landscape goes to 1920x1080, portrait to 1080x1920.
# Usage: normalize.sh <in> <out.mp4>
set -euo pipefail
in="$1"; out="$2"
read -r trc w h rot < <(ffprobe -v error -select_streams v:0 \
  -show_entries stream=color_transfer,width,height:stream_side_data=rotation \
  -of default=nw=1 "$in" | awk -F= '{a[$1]=$2} END{print (a["color_transfer"]?a["color_transfer"]:"unknown"), a["width"], a["height"], (a["rotation"]?a["rotation"]:0)}')
if (( ${rot#-} % 180 == 90 )); then dw=$h; dh=$w; else dw=$w; dh=$h; fi
if (( dw >= dh )); then W=1920; H=1080; else W=1080; H=1920; fi
case "$trc" in
  arib-std-b67|smpte2084)
    tm="zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,"
    echo "HDR ($trc) -> tone-mapping to SDR bt709";;
  *) tm=""; echo "SDR source, no tone-map";;
esac
# ffmpeg auto-rotates from the display matrix before the filter graph.
ffmpeg -hide_banner -loglevel error -y -i "$in" \
  -vf "${tm}scale=${W}:${H}:force_original_aspect_ratio=decrease,pad=${W}:${H}:(ow-iw)/2:(oh-ih)/2,fps=30,format=yuv420p" \
  -c:v libx264 -preset medium -crf 18 \
  -color_primaries bt709 -color_trc bt709 -colorspace bt709 -color_range tv \
  -c:a aac -b:a 192k -ar 48000 -movflags +faststart "$out"
echo "wrote $out (${W}x${H}, 30 fps, bt709)"
