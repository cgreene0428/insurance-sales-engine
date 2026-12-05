# Captions

Burned-in captions (Facebook, TikTok, Reels) are Opus-style and on brand, never plain white subtitles. YouTube gets an .srt instead.

## Style
- Two or three words at a time, all caps, Inter Black. About 96px on 9:16, 78px on 4:5.
- White text, thick dark navy outline (#040F28), drop shadow.
- The word being spoken lights up in brand cyan #009CDE.
- Each new phrase pops in slightly: 85% to 100% scale over 0.09 seconds.
- Never put a carrier name in captions, even if he says it out loud.

## Timing
- Every word timed to the audio. Get word timestamps from a speech model that gives them (for example the sherpa-onnx zipformer English model) and line them up with the hand-corrected transcript.
- Fix names, numbers and flood terms by hand before burning in.
- Times must match the edited timeline, not the raw file: after jump cuts, shift each word by the total length removed before it.

## Words JSON (input to `scripts/make_captions.py`)
```json
[{"word": "This", "start": 0.12, "end": 0.30},
 {"word": "flood", "start": 0.30, "end": 0.58}]
```

## Commands
```bash
# 9:16 burned-in captions; caption centre y=1540, between the 1080 square (y 380 to 1460) and the bottom 300px
python3 scripts/make_captions.py words.json reels.ass --format 9x16
ffmpeg -i reels_nocaps.mp4 -vf "ass=reels.ass:fontsdir=/usr/share/fonts/opentype/inter" -c:a copy reels.mp4

# 4:5
python3 scripts/make_captions.py words.json fb.ass --format 4x5

# YouTube .srt (sentence-length lines, normal case)
python3 scripts/make_captions.py words.json youtube.srt --srt
```
Use `--y` to move the caption line and `--ban "Name1,Name2"` to drop carrier names (the script refuses to write a file that still contains a banned word).
