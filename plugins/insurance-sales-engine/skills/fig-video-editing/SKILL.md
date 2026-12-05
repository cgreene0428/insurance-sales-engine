---
name: fig-video-editing
description: "Use instead of video-making when editing Flood Insurance Guru videos or making their YouTube thumbnails: raw iPhone footage, jump cuts, intro and outro placement, logo, name lower third, graphics, B-roll, captions, redacted policy documents, thumbnails, and the YouTube, Facebook, TikTok and Reels versions."
---

# Flood Insurance Guru video editing

Follow the built-in video-making skill for rendering mechanics (one full render per request, preview busy frames first, 1080p30, H.264). For animated graphics (title cards, panels, lower thirds) HyperFrames is available: `/hyperframes` renders HTML to MP4 and is enabled in this repo's `.claude/settings.json`. This skill holds the house rules on top of it. Work through the steps in order; each step points to the reference file with the detail.

## The edit, step by step

1. **Inspect and normalize the raw file.** Run `scripts/probe.sh <file>`. It reports true orientation (rotation metadata: a 1080x1920 file with rotation -90 is landscape) and whether the footage is HDR (HLG or PQ, bt2020). Then run `scripts/normalize.sh <in> <out>`: it rotates, tone-maps HDR to SDR bt709 (zscale plus tonemap=hable) so colors aren't washed out, and conforms to 1920x1080, 30 fps, H.264.
2. **Transcript.** Get word timestamps from a speech model that provides them (for example the sherpa-onnx zipformer English model). Hand-correct names, numbers and flood terms. Save it as words JSON (see `references/captions.md`); every later step times off it.
3. **Tighten the talking head.** Jump cut every pause, breath and stumble. Never leave a 30 to 90 second uncut take.
4. **Build the structure** (`references/structure.md`): hook on Chris with the big title, intro bumper after "let's get started", name lower third, subscribe pop-up, "what we'll cover" list, section title cards, CTA banners, closing lower third, outro with the end screen held at least 7 seconds (`scripts/endscreen_hold.sh`).
5. **Graphics and B-roll pass** (`references/broll-and-graphics.md`): visuals on key terms, 35 to 50% coverage, relevance over quantity, proof first, stock second.
6. **Policy documents**, if any are shown: redact per `references/policy-documents.md`.
7. **Sound.** A soft whoosh on bigger moves only (section cards, panel slide-in, B-roll cuts). Never a click, pop or tick under text or list items. Music only on the intro and outro.
8. **Pre-render check** (below), then preview busy frames, then one full render.
9. **Verify the render** with `scripts/verify.sh <final.mp4>`.
10. **Thumbnail.** Build it with `scripts/make_thumbnail.py` from Chris's pose library (Drive folder Headshots-Thumbnails, faces sharpened with `scripts/restore_face.py`); see `references/thumbnails.md`. Its headline matches the title the video opens on.
11. **Platform versions.** Once the main edit is approved, make all four by default (`references/platform-versions.md`). Burned-in captions come from `scripts/make_captions.py`.

## Pre-render check (every item, every time)

- [ ] Every on-screen word proofread: no misspellings, no template placeholder text ("Subtitle", "TITLE TEXT HERE"), no em or en dashes, copy follows StoryBrand.
- [ ] No carrier, program or MGA name anywhere on screen or in captions, even if Chris says it.
- [ ] Policy documents fully redacted with labeled black bars, never blur.
- [ ] Logo top right for the whole video except during the intro, transparent, no white badge.
- [ ] One visual system: rounded corners, navy #003087, cyan #009CDE, white, one sans-serif family (Inter).
- [ ] Measured B-roll plus graphics coverage is 35 to 50% of runtime; nothing on screen stays unchanged longer than about 30 seconds.
- [ ] No B-roll over CTAs, personal stories, emotional moments, or while Chris points at something on location.
- [ ] Every stock clip previewed: no watermark (Getty), US-looking, matches the exact words.
- [ ] No click or pop sounds; no music under the teaching.
- [ ] Intro placed after the hook, never at the start; outro end screen holds at least 7 seconds; video never ends abruptly.
- [ ] Closing lower third: floodinsuranceguru.com / Call Chris: 205-451-4294.

## Deliverables

- The rendered files for each platform.
- The thumbnail (1280x720 JPG) plus two or three variants for YouTube Test & Compare.
- `.srt` captions for YouTube (`scripts/make_captions.py --srt`).
- A credit line for the YouTube description listing the Pexels photographers used (optional; Pexels doesn't require it).

## Reference files

| File | Read it when |
|---|---|
| `references/structure.md` | Building the hook, intro, lower thirds, cards, CTAs, outro |
| `references/broll-and-graphics.md` | Choosing, sourcing and placing B-roll and graphics |
| `references/platform-versions.md` | Making the Facebook, TikTok and Reels versions |
| `references/captions.md` | Burning in captions or writing the .srt |
| `references/policy-documents.md` | Any policy document appears on screen |
| `references/thumbnails.md` | Making the YouTube thumbnail (brand settings in `thumbnail-brand.json`) |
| `references/channel-style.md` | Why these rules exist: what the top videos did, past mistakes |
| `references/research-log.md` | Re-checking what top creators do; append new findings here |
