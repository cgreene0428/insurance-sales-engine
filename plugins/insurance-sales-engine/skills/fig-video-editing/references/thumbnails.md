# Thumbnails

Every Flood Insurance Guru thumbnail is finished with `scripts/make_thumbnail.py`, so they all look like one channel and every word is spelled exactly as written. An image model may draw the scene and Chris in it (integrated mode, below), never the text or the numbers.

## House style (what Chris picked, Dec 2026)
Four rounds on "What Flood Insurance Won't Pay For", then two more videos, settled this. Start every thumbnail here:
1. **Integrated, not pasted.** Chris drawn into the scene by the image model from his reference photos, lit like the scene (rim light, cinematic HDR). Cutout-on-photo was rejected twice as "not attention-catching" and "ChatGPT does better".
2. **Chris bright.** Always `lift` about 1.3 to 1.5 with `lift_region` about 0.42; ask the model for "face brightly lit from the front". "I look too dark" was the one note on the round he liked.
3. **Left third Chris, right two thirds the story.** Chest up, big face, a clear emotion: shock for a loss, frustrated for a hassle, a knowing smile while pointing for the answer, the phone held up for "AI got it wrong".
4. **Headline top right, 2 to 5 words on two lines**, white with a dark outline, the key word in a solid red block (`box_words`), sometimes the last word in yellow. Chris asked for more words than the 2-word versions.
5. **One proof on the scene:** red circle on the thing at stake (the detached garage, the car), a red DENIED `stamp`, a yellow dashed BFE `line` with a `tag`, or a row of `items` tiles with red X's when the topic is a list of exclusions (Chris asked for the row).
6. **A dramatic sky:** storm clouds with sun breaking through, or a sunset; brown floodwater; US suburban homes.
7. **Accurate before loud.** Never claim more than the video says: "IS YOUR GARAGE COVERED?" not "YOUR GARAGE ISN'T COVERED"; never cross out something the policy covers (the old ChatGPT thumbnail crossed out living expenses, which his private policy pays).

Live picks (Dec 6 2026):

| Video | Live | Test & Compare variants | Winner |
|---|---|---|---|
| What Flood Insurance Won't Pay For (PtYZeTT3xqA) | E2 "WON'T PAY FOR THIS?" pointing + item row | E1 shock "FLOOD WON'T PAY FOR THIS?", E3 "$0 FOR ANY OF THIS?" | no test data (Dec 13: 12 views) |
| Do You Need 1 Foot Above BFE to Change Your Flood Zone? (SPThsnJkXwc) | G2 "AI GOT THIS WRONG" phone held up | G1 "NEED 1 FOOT ABOVE BFE?" BFE line, G3 "INCHES NOT A FOOT" | no test data (Dec 13: 17 views) |
| Flood Insurance Denied: Why Your Home Loan Closing Is Delayed (hUIXqDq3W30) | H2 "CLOSING DELAYED!" DENIED stamp | H1 "IS YOUR GARAGE COVERED?", H3 "1 POLICY ISN'T ENOUGH" | no test data (Dec 13: 10 views) |

Dec 13 check: vidIQ showed no saved tests for any of the three. Either the tests were never started in YouTube Studio or the vidIQ extension hasn't opened Studio's A/B Tests page to read them. At 10 to 17 views a week, a test can't pick a winner anyway: YouTube needs far more impressions. When a test ends, fill in the winner (vidIQ `vidiq_youtube_ab_test_list`, needs the vidIQ extension) and move any lesson into the list above. Specs and source images for every variant are in `thumbnails/<videoId>/` at the repo root.

## What converts (Dec 2026 research, see research-log.md)
From 10 breakout videos in flood, home insurance and real estate (videos beating their channel average 4x to 1000x) and vidIQ's thumbnail changes that doubled views per hour:
1. **A big, sharp headshot.** The head fills 35 to 45% of the frame height; shoulders run off the bottom. One strong expression that matches the promise.
2. **Two to four huge words**, spread over about half the frame. White with a thick dark outline, the key word in yellow, the loss word in red ("POLICY DROPPED", "OUTSIDE THE ZONE?!").
3. **The real scene, full frame and sharp** (aerial flooded neighborhood, the actual house), not a blurred backdrop or boxed cards.
4. **Marks drawn on the scene**: a red circle on the house, a yellow line along the flood zone boundary, an arrow.
5. **One number as the hook**, with the old price crossed out ("$4000/YR" struck, "$3000/YR"; "$6,000 TO INSURE?").
6. **Loud, not polite.** Chris's feedback on the first round (Dec 2026): "not attention-catching enough". What fixed it: crop in so the subject (the car, the pool) is big (`background_zoom` + `zoom_center`), `"grade": "punch"` (strong color, contrast, dark vignette), a bigger face (`face_size` 0.40 to 0.42), the key word in a solid red block (`box_words`), a soft light behind his head (`backlight`, strength 0.35), and one huge mark. Use these by default.
7. Natural look: no outline around the person (Chris's call: outlines look unauthentic). A soft shadow separates him from the scene.

Our own top three (Zone A vs AE 11.7k views, Building in Flood Zones 9.9k, Is AE Bad? 8.1k) already did 1, 2 and 5. The seven best old thumbnails used seven different looks; this system fixes that.

## Integrated mode (Chris's preferred look, Dec 2026)
Pasting a cutout always looks pasted; ChatGPT-style thumbnails win because Chris is lit like the scene. So:
1. Generate the full picture (Chris + scene, no text) with vidIQ `vidiq_image_generate`, passing his sharpened pose photos from the vidIQ library as reference images (`chris-shock.jpg` 0046c871-fdcb-44af-b535-af0c5101a62f, `chris-point-right.jpg` 7890aa8c-0620-4ac0-b768-396e9e8d86a7, `chris-think-point-up.jpg` e03ff26f-0470-422b-b346-295ed2d1fb20). Prompt: him on the left third, chest up, the pose, the scene on the right, "cinematic HDR, crisp face, rim light, saturated", "leave top right free for text", "no text, no letters, no logos".
2. Check the face really looks like Chris; regenerate if not.
3. Run the builder with no `person`: `"background": "ai.jpg"`, `headline_position` top or bottom, `text_x0` about 620 so the words sit right of him, `box_words`, and the marks.
The words always come from the builder, so spelling is exact.

## Chris's pose library
Photos are in Drive, folder **Headshots-Thumbnails**; `thumbnail-poses.json` lists each pose with its Drive file id, emotion, pointing direction, sharpness and face box. Same black GURU polo in every shot.

| Pose | Use for | Note |
|---|---|---|
| `shock` | price jump, bad news, warnings | restore face |
| `double_point_right` | good news, guides, "look at this" | restore face, best overall |
| `point_right_smile` | friendly guide, the answer | restore face |
| `think_point_up` | questions, comparisons | restore face |
| `think_point_left` | skeptical | points away from the text; sharpest photo |
| `point_left_wow` | avoid | very soft, and restoration distorts the side profile |

**Setup per pose (once, then reuse the PNG):**
```bash
python3 scripts/make_thumbnail.py --pose-cutout "shock headshot sometimes in life.jpg" shock.png
python3 scripts/restore_face.py shock.png shock_sharp.png --pose shock      # CodeFormer, fidelity 0.8
```
The photos in the session are soft (focus landed on the wall). `restore_face.py` runs CodeFormer locally, nothing is uploaded, and blends only the face back in. Use fidelity 0.8 (closer to the real photo); lower invents more detail. Don't use it on side profiles. GFPGAN is available (`--model gfpgan`) but distorted the mouth in testing.

**Next photo session:** focus on the eyes (tap the face, or use a narrower aperture), same polo, and add poses that point right at chest height, a worried look, arms crossed, and thumbs up. Chris always sits on the left, so poses pointing right (toward the words) are the most useful.

Sizing is by face, not body: with `"pose"` set, the face box is scaled to 33% of the frame height and centered at 19% across and 36% down, so his head is the same size in every thumbnail whatever his arms are doing. The body is always pushed to run off the bottom edge.

## Pick the setup from the video's promise

| Video is about | Pose | Spec pieces |
|---|---|---|
| A question or warning | `shock` or `think_point_up` | headline + `marks` (circle the house) |
| Two options | `think_point_up` | `background_right` + `labels` (two-scene split) |
| A price change | `shock` (increase) or `double_point_right` (saving) | `old` + `new` (+ `direction: "down"` for a saving) |
| A guide | `double_point_right` or `point_right_smile` | headline only, or `inset` proof photo |

## Headline rules
- Five words or fewer (the script refuses more). It names the topic people searched for (AE, Zone A, LOMA, renewal) plus the stake. Complement the title, don't repeat it.
- Line breaks are chosen automatically: biggest type, balanced lines, never a lone small word (IS, A, OR). Force breaks with `|`: `"ZONE A | OR AE?"`.
- `highlight`: a list (those words in yellow) or `{"AE": "accent", "BAD?": "red"}`. Red only for a loss or price increase; a saving is yellow.
- No carrier names, no em or en dashes, no placeholder text (checked; add carrier names to `banned_words` in `thumbnail-brand.json`).
- Matches the big title the video opens on (`structure.md`, hook).

## Spec reference
```json
{"background": "flooded_street.jpg", "person": "shock_sharp.png", "pose": "shock",
 "headline": "IS AE BAD?", "highlight": {"AE": "accent", "BAD?": "red"},
 "marks": [{"type": "circle", "at": [950, 540], "r": 220, "ry": 150}]}

{"background": "zone_a_house.jpg", "background_right": "zone_ae_house.jpg",
 "person": "think_point_up_sharp.png", "pose": "think_point_up",
 "headline": "ZONE A | OR AE?", "highlight": ["AE?"], "headline_share": 0.42,
 "labels": [{"text": "Zone A"}, {"text": "Zone AE", "color": "red"}]}

{"background": "house.jpg", "person": "shock_sharp.png", "pose": "shock",
 "headline": "FLOOD RENEWAL", "highlight": ["RENEWAL"], "headline_share": 0.4,
 "old": "$540", "new": "$2,741"}

{"background": "house.jpg", "person": "double_point_right_sharp.png", "pose": "double_point_right",
 "headline": "FLOOD ZONE AE GUIDE", "highlight": ["AE"], "headline_share": 0.62}
```
Marks (1280x720 coordinates): `tag` (`text`, `at`, `size`: a label such as BFE), `stamp` (`text`, `at`, `size`, `angle`: a red rubber stamp such as DENIED), `line` with `"dashed": true`, `circle` (`at`, `r`, `ry`), `x` (`at`, `r`: red cross over an item that is not covered), `line` (`points`, yellow by default: use it for a flood zone boundary on an aerial photo), `arrow` (`from`, `to`). Other options: `grade: "punch"`, `background_zoom` + `zoom_center` (fractions of the source), `box_words` (`{"COVERED!": "red"}`), `items` (cut-out PNGs shown as tiles with a red X, + `items_h`, `items_x0`), `backlight` (+ `backlight_strength`, `backlight_color`), `person_pop`, `lift` (gamma, about 1.5: brightens Chris in an AI-integrated image) + `lift_region` (share of the width, about 0.42), `headline_position: "bottom"`, `headline_share`, `headline_lines`, `face_size`, `face_x`, `face_y`, `background_focus`, `background_blur` (default none), `inset` (+ `inset_width`, `inset_tilt`), `split_x`, `outline` (0 by default), `logo`, `ban`.

## Backgrounds
In order: a frame from the video's own location; a real photo of the property type; an aerial of a flooded US neighborhood (best with a yellow zone line and a red circle); a FEMA map screenshot; an AI scene ("no text, no people, US suburban homes, flooding"), checked for US look and no text.

## Steps
1. Read the transcript (vidIQ `vidiq_video_transcript`); pick the stake and the proof. Write three headline options, each a different angle (the question, the hook the video opens on, the answer).
2. Generate three integrated pictures in one `vidiq_image_generate` call (about 12 credits each), one per angle, with the reference photos. Check the faces.
3. Write a spec per picture: `background`, `lift`, headline, `box_words`, `text_x0`, and the proof mark.
4. `python3 scripts/make_thumbnail.py spec.json thumb.jpg` writes the 1280x720 JPG (under YouTube's 2 MB limit) and `thumb_check.jpg`.
5. Open `thumb_check.jpg`: headline and proof readable at phone size (320x180), headline at sidebar size (168x94), contrast holds in grayscale.
6. Show Chris all three (the review page works well); he picks one, the other two go to YouTube Test & Compare (set up by hand in YouTube Studio; no tool can start a test).
7. Save specs, source pictures and JPGs in `thumbnails/<videoId>/`, commit and push; set the pick with vidIQ `vidiq_update_video_thumbnail` using the file's raw GitHub URL.
