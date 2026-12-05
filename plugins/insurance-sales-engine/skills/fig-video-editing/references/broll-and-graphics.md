# B-roll and graphics

## The numbers
- **Coverage:** B-roll plus graphics cover 35 to 50% of runtime. Going well past half hurts: in a published A/B test the 70% B-roll version lost viewers at nearly every transition; 40% did best.
- **Shot length:** 3 to 6 seconds each (longer only for a process or demonstration).
- **Pacing:** something changes on screen about every 10 to 15 seconds in the first 3 minutes, then every 20 to 30 seconds. Never more than about 30 seconds with nothing changing.
- Graphics count toward coverage, but graphics alone are not B-roll: the long-form YouTube cut also needs real footage cutaways.

How to measure coverage: list every overlay interval (start, end) from the edit plan, merge overlaps, sum, divide by runtime. Report the number before rendering.

## What to show
- Add visuals whenever he mentions key terms (costs, flood zones, carriers, deadlines) so viewers see what they gain or lose.
- Real footage cutaways timed to the exact words (multiple buildings, flood risk, private companies, commercial property, claim time, damage).
- **Relevance beats quantity:** every clip must show the exact thing he is saying. If nothing literally matches, stay on Chris or use a graphic. A generic "person typing" or "couple looking at bills" clip is worse than no clip.
- **Proof first, stock second.** Preference order:
  1. Real proof: screenshots of real customer questions or comments with names hidden, FEMA flood map screenshots, FEMA or FloodSmart pages, news headlines, redacted policy pages, the actual website form.
  2. Chris's own footage of the property or neighborhood.
  3. Stock.

## When not to cut away
- Calls to action, personal stories and emotional moments: stay on camera. (One creator's test found CTAs over B-roll converted about 40% worse.)
- When he points at something on location ("like you can see right here", "does this building look like..."): keep his shot full frame.
- Mid-thought: cut to B-roll only at the end of a sentence or a natural pause.

## How it looks
- Fade each clip in and out over about 0.25 seconds; keep his audio running underneath. Soft whoosh on the cut.
- **Split-screen shift** (16:9) for lists, numbers and data: Chris in a rounded video window on the left (about x 60 to 1060), graphic panel on the right on a light brand background. Number callouts are big ($250,000, $500,000). While a panel is up, B-roll plays inside his window so the graphic stays visible.
- **Framed inserts:** when no panel is up, stock B-roll goes in a framed rounded insert over his dimmed shot, so the presenter context stays. Real location footage and aerial flooding can go full screen.
- **Comparisons:** NFIP vs private side by side as two labeled circles or cards on either side of him, prices under them. Cyan for the better number; red only for a price increase.
- **Key-phrase callouts, not subtitles:** short phrases on screen when he says a key term, always on the same side of the frame (the open side next to his face) for the whole video. Full YouTube captions come from the .srt.

## Sourcing
- The Drive "B Roll" folders belong to other clients. Never use them for Flood Insurance Guru.
- Search free stock with vidIQ `find_broll` (landscape, at least 6 seconds). Its Pexels MP4 links download directly.
- Prefer US-looking footage: US apartment complexes, office parks, shopping plazas, US flooding.
- Check a preview frame of every clip before using it: no watermarks, obviously American, matches the words. Extract one with `ffmpeg -ss 2 -i clip.mp4 -frames:v 1 preview.jpg`.
- Keep a list of Pexels photographers used for the description credit line.
