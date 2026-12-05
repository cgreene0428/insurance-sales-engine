#!/usr/bin/env python3
"""Bring a soft or out-of-focus face back into focus, locally (no upload).

Runs a face-restoration model (CodeFormer by default, or GFPGAN 1.4) on the
face area of a pose cutout and blends it back with a feathered oval, so only
the face changes and the cutout's transparency is kept.

Usage:
  restore_face.py in.png out.png --face X Y SIZE [--model codeformer|gfpgan] [--fidelity 0.7] [--strength 1.0]
  restore_face.py in.png out.png --pose shock      # face box from thumbnail-poses.json

Models (first run downloads them to ~/.cache/facemodels from the facefusion
GitHub release; Hugging Face is blocked in some environments):
  codeformer.onnx  ~377 MB   --fidelity: 0 = most detail invented, 1 = closest to the photo
  gfpgan_1.4.onnx  ~340 MB   stronger, can look smoother
"""
import argparse, json, os, sys, urllib.request
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.expanduser("~/.cache/facemodels")
URL = "https://github.com/facefusion/facefusion-assets/releases/download/models-3.0.0/{}.onnx"
FILES = {"codeformer": "codeformer", "gfpgan": "gfpgan_1.4"}


def model_path(name):
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, FILES[name] + ".onnx")
    if not os.path.exists(p):
        print(f"downloading {FILES[name]}.onnx ...", file=sys.stderr)
        urllib.request.urlretrieve(URL.format(FILES[name]), p)
    return p


def restore(img, face, model="codeformer", fidelity=0.7, strength=1.0):
    import onnxruntime as ort
    rgba = img.convert("RGBA")
    x, y, s = face
    cx, cy = x + s / 2, y + s * 0.55
    side = int(s * 2.0)                     # FFHQ-style crop: face plus hair and chin
    box = (int(cx - side / 2), int(cy - side / 2), int(cx + side / 2), int(cy + side / 2))
    # the model needs an opaque image: put the cutout on mid grey
    flat = Image.alpha_composite(Image.new("RGBA", rgba.size, (128, 128, 128, 255)), rgba).convert("RGB")
    crop = flat.crop(box).resize((512, 512), Image.LANCZOS)
    a = (np.asarray(crop, dtype=np.float32) / 255.0 - 0.5) / 0.5
    a = a.transpose(2, 0, 1)[None]
    sess = ort.InferenceSession(model_path(model), providers=["CPUExecutionProvider"])
    feeds = {"input": a}
    if model == "codeformer":
        feeds["weight"] = np.array(fidelity, dtype=np.float64)
    out = sess.run(None, feeds)[0][0]
    out = ((np.clip(out, -1, 1) + 1) / 2 * 255).transpose(1, 2, 0).astype(np.uint8)
    fixed = Image.fromarray(out).resize((box[2] - box[0], box[3] - box[1]), Image.LANCZOS)
    # feathered oval over the face only, never outside the person
    m = Image.new("L", fixed.size, 0)
    w, h = fixed.size
    ImageDraw.Draw(m).ellipse((w * 0.17, h * 0.12, w * 0.83, h * 0.92), fill=int(255 * strength))
    m = m.filter(ImageFilter.GaussianBlur(w * 0.06))
    full_mask = Image.new("L", rgba.size, 0); full_mask.paste(m, box[:2])
    full_mask = Image.fromarray(np.minimum(np.asarray(full_mask), np.asarray(rgba.getchannel("A"))))
    layer = Image.new("RGB", rgba.size); layer.paste(fixed, box[:2])
    rgb = Image.composite(layer, rgba.convert("RGB"), full_mask)
    res = rgb.convert("RGBA"); res.putalpha(rgba.getchannel("A"))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inp"); ap.add_argument("out")
    ap.add_argument("--face", nargs=3, type=int)
    ap.add_argument("--pose")
    ap.add_argument("--model", choices=FILES, default="codeformer")
    ap.add_argument("--fidelity", type=float, default=0.7)
    ap.add_argument("--strength", type=float, default=1.0)
    a = ap.parse_args()
    face = a.face
    if a.pose:
        poses = json.load(open(os.path.join(HERE, "..", "references", "thumbnail-poses.json")))["poses"]
        face = poses[a.pose]["face"]
    if not face: sys.exit("give --face X Y SIZE or --pose NAME")
    restore(Image.open(a.inp), face, a.model, a.fidelity, a.strength).save(a.out)
    print(f"wrote {a.out} ({a.model}, fidelity {a.fidelity})")


if __name__ == "__main__":
    main()
