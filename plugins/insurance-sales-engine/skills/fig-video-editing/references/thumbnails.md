# Thumbnails

Every Flood Insurance Guru thumbnail is built with `scripts/make_thumbnail.py`, so they all look like one channel and every word is spelled exactly as written. Image models (ChatGPT, vidIQ, HeyGen) may make a background scene, but never the text, Chris, or the numbers.

## Why a fixed system
The seven best videos had seven different looks: different fonts (condensed, italic, script), yellow, white, pink, red, and Chris on either side. The ones that did best (oon_iXMJ9k4 11.7k views, I4izo_TOGIE 9.9k, nuzReXJE7b8 8.1k) share the same bones, so the system locks those in:
- Chris cut out on the **left**, chest up, with a white sticker edge, one clear expression.
- A **short headline top right**: five words or fewer, in Inter Black (the same font as the video graphics), white with navy outline or in a navy band, key word in yellow.
- **One proof element lower right** that shows what the video is about: the flood map, the house, the two options, or the price.
- The same navy wash behind the text so it always reads.

## Pick the layout from the video's promise

| Video is about | Layout | Expression | Example |
|---|---|---|---|
| A question or warning | `question` | Shocked or worried | IS AE BAD? + house photo + red arrow |
| Two options compared | `versus` | Pointing at the cards | ZONE A vs AE, NFIP vs PRIVATE |
| A price change or saving | `result` | Shocked (increase) or smiling (saving) | FLOOD RENEWAL: $540 to $2,741 |
| A guide or list | `guide` | Smiling, pointing at the words | FLOOD ZONE / AE / GUIDE |

## Headline rules
- Five words or fewer (the script refuses more). It names the topic people searched for (AE, Zone A, LOMA, renewal) plus the stake.
- Complement the title, don't repeat it. Title: "Is Flood Zone AE Bad? What to Know Before You Buy". Thumbnail: "IS AE BAD?".
- Real numbers from the video, rounded the way Chris says them. Red is only for a price increase; a saving uses yellow.
- No carrier names, no em or en dashes, no placeholder text (the script checks all three; add carrier names to `banned_words` in `thumbnail-brand.json`).
- The thumbnail headline matches the big title Chris's video opens on (see `structure.md`, hook). People who click see the promise again in the first second.

## Inputs

**Pose library (do this once).** Take 8 to 10 photos of Chris in good light against a plain wall, chest up, in the channel outfit. Poses: shocked (hands on face), worried, pointing right, pointing up, thinking, smiling, arms crossed, thumbs up. Cut each out once (needs `pip install "rembg[cpu]"` the first time; it downloads a 176 MB person-cutout model):
```bash
python3 scripts/make_thumbnail.py --cutout photo.jpg pose_shocked.png
```
Keep the PNGs in the Drive folder "_Thumbnail Poses" and reuse them. A frame from the video works too: export one where his expression is strong.

**Background.** In order of preference: a frame from the video's own location, a real photo of the property type, a FEMA map screenshot, then an AI scene. For an AI scene, ask for "no text, no people, US suburban homes, flooding" and check it looks American. The script blurs and darkens it so the text reads.

**Proof element.** `subject` (photo for `question`), `cards` (for `versus`), `old` and `new` (for `result`). Policy pages follow `policy-documents.md`.

## Spec examples
```json
{"layout": "question", "background": "lake.jpg", "person": "pose_shocked.png", "subject": "house.jpg",
 "headline": [{"text": "IS AE BAD?", "style": "band", "highlight": ["BAD?"]}], "headline_share": 0.36}

{"layout": "versus", "background": "water.jpg", "person": "pose_point.png", "headline_share": 0.3,
 "headline": [{"text": "ZONE A vs AE", "highlight": ["VS"]}],
 "cards": [{"label": "Zone A", "sub": "No BFE", "image": "map_a.jpg"},
           {"label": "Zone AE", "sub": "BFE shown", "sub_color": "navy", "image": "map_ae.jpg"}]}

{"layout": "result", "background": "house.jpg", "person": "pose_shocked.png", "headline_share": 0.34,
 "headline": [{"text": "FLOOD RENEWAL", "style": "band", "highlight": ["RENEWAL"]}],
 "old": "$540", "new": "$2,741"}

{"layout": "guide", "background": "house.jpg", "person": "pose_smile.png",
 "headline": [{"text": "FLOOD ZONE", "weight": 0.8}, {"text": "AE", "weight": 1.8, "highlight": ["AE"]},
              {"text": "GUIDE", "style": "band", "weight": 0.9}]}
```
Optional fields: `person_scale` (default 0.97 of the height), `person_x`, `background_blur` (default 3), `logo`, `ban` (extra banned words for this video), `cards[].price` and `cards[].better` (the better price shows in yellow), `direction: "down"` on `result` for a saving.

## Steps
1. Pick the layout from the table and write three headline options. Choose the one that reads fastest.
2. Pick the pose that matches the emotion of the promise.
3. Gather the background and proof element.
4. `python3 scripts/make_thumbnail.py spec.json thumb.jpg` writes the 1280x720 JPG (under YouTube's 2 MB limit) and `thumb_check.jpg`.
5. Open `thumb_check.jpg`. The headline and the proof must be readable at phone size (320x180) and the headline at sidebar size (168x94). The grayscale copy shows whether the contrast holds.
6. Optional: score it with vidIQ `score_thumbnail` (treat the score as a hint, not a verdict).
7. Make two or three variants for YouTube Test & Compare. Change one thing per variant: the headline, the pose, or the proof element.
