# Flood map thumbnail generator

Makes 1280×720 YouTube thumbnails for The Flood Insurance Guru's "New Flood Maps" videos.

**Hybrid approach.** Only the background art comes from AI (or any photo). The presenter cutout, logo, headline and badges are all drawn in code. That means county and town names are always spelled exactly as written in `map_videos.json`. No more "1FE 12.0'" or duplicated counties.

## Layout

- **Background:** an aerial flood-map style image, with blue for the old zone and red for the new zone.
- **Left:** the presenter cutout with a white outline and a drop shadow.
- **Right, top to bottom:**
  - Area headline: white text with a black stroke.
  - "NEW FLOOD MAPS": yellow text on a red banner.
  - Towns strip: navy plate.
  - Hook box: "IN A FLOOD ZONE NOW?" in black on yellow.
- **Top-left:** state map badge drawn from real county boundaries (`data/counties.json`, US Census via plotly/datasets). The video's counties are yellow, and small ones get a red ring. The old/new zone legend shows only when a video has no `state`.
- **Top-right:** Guru logo.

## Setup

```bash
pip install pillow "rembg[cpu]"   # rembg is only needed to make new cutouts
```

The logo and font are committed. Presenter photos and backgrounds are gitignored because this repo is public:

| Path | What | Source (Google Drive) |
|---|---|---|
| `assets/brand/logo.png` | TFIG full-colour logo | `Brand/Logos/tfig-logo-full-color-rgb-320px-w-300ppi.png` |
| `assets/brand/Anton-Regular.ttf` | Headline font (SIL OFL) | google/fonts on GitHub |
| `assets/presenter/*.png` | Background-removed poses | `Headshots-Thumbnails/*.jpg` |
| `assets/backgrounds/*.png` | AI background art | generated |

Presenter poses:
- `double-point-right` (default)
- `point-right-smile`
- `think-point-up`
- `think-point-left`
- `point-left-shock`
- `shock-hands-head`

### Making a new cutout

```python
from rembg import remove, new_session
from PIL import Image
s = new_session("birefnet-portrait")   # keeps blurred hands; isnet/u2net dropped them
im = Image.open("photo.jpg").convert("RGB")
out = remove(im, session=s); out.crop(out.getbbox()).save("assets/presenter/new-pose.png")
```

## Usage

```bash
python3 make_thumbnail.py                      # every video in map_videos.json -> out/
python3 make_thumbnail.py --only tIC0x4sxDtI   # one video
python3 make_thumbnail.py --area "Sevier County, TN" --towns "Gatlinburg,Sevierville" \
    --bg assets/backgrounds/mountain.png --pose think-point-up --video-id NEWID
```

### `map_videos.json` fields

| Field | Required? | Meaning |
|---|---|---|
| `video_id` | | Names the output file `out/<video_id>.png`. |
| `area` | required | Headline text. Names over 18 characters wrap at `&` or the comma. |
| `towns` | | List shown on the strip. |
| `hook` | | Text for the hook box. Default: "IN A FLOOD ZONE NOW?" |
| `pose` | | Which presenter cutout to use. |
| `bg` | | Background image. If unset, the script looks for `assets/backgrounds/<video_id>.*`, then `assets/backgrounds/default.*`, and finally draws a flood map. |
| `state` | | Two-letter state code; draws the state badge. |
| `counties` | | County FIPS codes to highlight on the badge. |
| `badge` | | Badge style: `card` (default), `dark`, `float` or `pin`. |
| `legend` | | Show the zone legend. Default: only when there is no state badge. |

**Rule for names:** use only names that appear in the video's verified title or transcript. Do not guess at counties or towns.
