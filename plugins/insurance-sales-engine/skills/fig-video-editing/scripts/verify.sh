#!/usr/bin/env bash
# Check a finished render against the house delivery spec.
# Usage: verify.sh <final.mp4> [expected WxH, default 1920x1080]
set -uo pipefail
f="$1"; want="${2:-1920x1080}"; fail=0
ok(){ echo "  ok    $*"; }; bad(){ echo "  FAIL  $*"; fail=1; }
eval "$(ffprobe -v error -select_streams v:0 \
  -show_entries stream=codec_name,width,height,avg_frame_rate,color_transfer,pix_fmt -of default=nw=1 "$f" \
  | sed -E 's/^([a-z_]+)=(.*)$/\1="\2"/')"
codec=${codec_name:-}; w=${width:-}; h=${height:-}; fr=${avg_frame_rate:-0/1}; trc=${color_transfer:-unknown}; pf=${pix_fmt:-}
dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$f")
echo "$f"
[[ "$codec" == h264 ]] && ok "H.264" || bad "codec is $codec, want h264"
[[ "${w}x${h}" == "$want" ]] && ok "${w}x${h}" || bad "size ${w}x${h}, want $want"
fps=$(awk -v r="$fr" 'BEGIN{split(r,a,"/"); printf "%.2f", a[1]/a[2]}')
[[ "$fps" == 30.00 || "$fps" == 29.97 ]] && ok "${fps} fps" || bad "${fps} fps, want 30"
[[ "$pf" == yuv420p ]] && ok "yuv420p" || bad "pix_fmt $pf, want yuv420p"
[[ "$trc" == arib-std-b67 || "$trc" == smpte2084 ]] && bad "still HDR ($trc): run normalize.sh" || ok "SDR ($trc)"
ffprobe -v error -select_streams a:0 -show_entries stream=codec_name -of csv=p=0 "$f" | grep -q . \
  && ok "has audio" || bad "no audio track"
# Abrupt ending: the last second should not be the talking head at full volume.
peak=$(ffmpeg -hide_banner -sseof -1 -i "$f" -vn -af volumedetect -f null - 2>&1 | grep -o 'max_volume: [-0-9.]*' | awk '{print $2}')
echo "  info  last-second audio peak ${peak:-?} dB (should be quiet or music, not speech)"
# Silent gaps over 1.5 s in the body usually mean a missed jump cut.
gaps=$(ffmpeg -hide_banner -i "$f" -vn -af silencedetect=n=-40dB:d=1.5 -f null - 2>&1 | grep -c silence_end)
echo "  info  ${gaps} silent stretches over 1.5 s (check each is intentional)"
echo "  info  duration ${dur}s"
exit $fail
