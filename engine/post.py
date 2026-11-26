"""Post (system python3 + numpy + pillow): bloom, vignette, Korean text overlay, encode.
python3 engine/post.py --ep ep00_test --frames build/frames --start 1 --end 38 --out out/chunk_000.mp4
python3 engine/post.py --ep ep00_test --frames build/frames --start 75 --end 75 --out out/still.png
Text is drawn with Pillow + Noto Sans CJK (not Blender text objects, not libass) so Hangul never breaks.
Layout is designed on 1080x1920 and scaled to the actual frame width.
"""
import argparse
import glob
import json
import os
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT_CANDIDATES = [
    os.path.join(ROOT, "assets", "fonts", "NotoSansKR-Bold.otf"),
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
]
_FC = {}


def font_path():
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            return p
    hits = glob.glob("/usr/share/fonts/**/NotoSansCJK*Bold*.tt[cf]", recursive=True)
    if hits:
        return hits[0]
    sys.exit("[post] Korean font not found. apt-get install fonts-noto-cjk")


def font(size):
    size = max(8, int(size))
    if size not in _FC:
        p = font_path()
        idx = 1 if p.endswith(".ttc") else 0      # ttc index 1 = KR
        _FC[size] = ImageFont.truetype(p, size, index=idx)
    return _FC[size]


def smooth(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def fade(t, st, en, fin=0.25, fout=0.22):
    if t < st or t >= en:
        return 0.0
    return min(smooth((t - st) / fin), smooth((en - t) / fout))


# ---------------------------------------------------------------- image post
def post_fx(img, cfg):
    a = np.asarray(img, dtype=np.float32) / 255.0
    a = np.clip(a * cfg.get("exposure", 1.0), 0, 1)
    b = cfg.get("bloom", 0.0)
    if b > 0:
        h, w = a.shape[:2]
        lum = a @ np.array([0.2126, 0.7152, 0.0722], np.float32)
        thr = cfg.get("bloom_threshold", 0.8)
        mask = np.clip((lum - thr) / (1 - thr), 0, 1)[..., None]
        hi = Image.fromarray((a * mask * 255).astype(np.uint8)).resize((w // 4, h // 4), Image.BILINEAR)
        hi = hi.filter(ImageFilter.GaussianBlur(w / 160)).resize((w, h), Image.BILINEAR)
        a = 1 - (1 - a) * (1 - np.asarray(hi, np.float32) / 255.0 * b * 2.2)   # screen blend
    v = cfg.get("vignette", 0.0)
    if v > 0:
        h, w = a.shape[:2]
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        r = np.sqrt(((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2) / 1.414
        a = a * (1 - v * np.clip(r - 0.35, 0, 1)[..., None] * 1.6)
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))


# ---------------------------------------------------------------- text blocks
def text_layer(s, size, fill=(255, 255, 255), stroke=0, stroke_fill=(8, 10, 24)):
    f = font(size)
    d = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
    l, t, r, b = d.textbbox((0, 0), s, font=f, stroke_width=stroke)
    im = Image.new("RGBA", (r - l + 8, b - t + 8), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((4 - l, 4 - t), s, font=f, fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)
    return im


def paste(base, im, cx, cy, alpha=1.0, scale=1.0):
    if alpha <= 0.01:
        return
    if scale != 1.0:
        im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.BICUBIC)
    if alpha < 1.0:
        im = im.copy()
        im.putalpha(im.getchannel("A").point(lambda v: int(v * alpha)))
    base.alpha_composite(im, (int(cx - im.width / 2), int(cy - im.height / 2)))


def sub_box(s, k):
    """bottom caption: 980px rounded box, bold, nearly opaque (경쟁 계정 구조)."""
    t = text_layer(s, 54 * k, (255, 255, 255))
    if t.width > 924 * k:
        t = t.resize((int(924 * k), int(t.height * 924 * k / t.width)), Image.BICUBIC)
    w, h = int(980 * k), int(t.height + 44 * k)
    box = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(box).rounded_rectangle((0, 0, w - 1, h - 1), radius=int(22 * k), fill=(6, 8, 18, 215))
    box.alpha_composite(t, ((w - t.width) // 2, (h - t.height) // 2))
    return box


def card(big, small, k):
    b = text_layer(big, 124 * k, (255, 214, 40), stroke=int(9 * k))
    s = text_layer(small, 46 * k, (255, 255, 255), stroke=int(5 * k)) if small else None
    w = max(b.width, s.width if s else 0) + int(60 * k)
    h = b.height + (s.height if s else 0) + int(40 * k)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((0, 0, w - 1, h - 1), radius=int(34 * k), fill=(6, 8, 18, 118))
    im.alpha_composite(b, ((w - b.width) // 2, int(14 * k)))
    if s:
        im.alpha_composite(s, ((w - s.width) // 2, int(14 * k) + b.height))
    return im


def badge(s, k):
    t = text_layer(s, 40 * k, (255, 255, 255))
    w, h = t.width + int(44 * k), t.height + int(20 * k)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, fill=(10, 14, 34, 160),
                                         outline=(255, 255, 255, 235), width=max(1, int(3 * k)))
    im.alpha_composite(t, ((w - t.width) // 2, (h - t.height) // 2))
    return im


_CACHE = {}


def cached(key, fn):
    if key not in _CACHE:
        _CACHE[key] = fn()
    return _CACHE[key]


def overlay(img, spec, t):
    W, H = img.size
    k = W / 1080.0
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    lines = spec.get("timeline", {}).get("lines") or spec.get("lines", [])
    for b in spec.get("badges", []):
        a = fade(t, b["start"], b["end"])
        if a:
            paste(lay, cached(("badge", b["text"], W), lambda: badge(b["text"], k)), W / 2, 210 * k, a)
    for c in spec.get("cards", []):
        a = fade(t, c["start"], c["end"], 0.22, 0.22)
        if a:
            pop = 0.92 + 0.08 * smooth((t - c["start"]) / 0.22)
            paste(lay, cached(("card", c["big"], c.get("small"), W), lambda: card(c["big"], c.get("small"), k)),
                  W / 2, 370 * k + 60 * k, a, pop)
    for ln in lines:
        if not ln.get("cap"):
            continue
        a = fade(t, ln["start"], ln["end"])
        if a:
            paste(lay, cached(("sub", ln["cap"], W), lambda: sub_box(ln["cap"], k)), W / 2, 1400 * k, a)
    out = img.convert("RGBA")
    out.alpha_composite(lay)
    return out.convert("RGB")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ep", required=True)
    ap.add_argument("--frames", required=True)
    ap.add_argument("--start", type=int, required=True)
    ap.add_argument("--end", type=int, required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    with open(os.path.join(ROOT, "episodes", a.ep + ".json"), encoding="utf-8") as f:
        spec = json.load(f)
    tl = os.path.join(ROOT, "build", "timeline.json")
    if os.path.exists(tl):
        with open(tl, encoding="utf-8") as f:
            spec["timeline"] = json.load(f)
    fps = spec.get("fps", 30)
    cfg = spec.get("post", {})
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)

    def frame(fn):
        p = os.path.join(a.frames, f"f_{fn:04d}.png")
        img = Image.open(p).convert("RGB")
        return overlay(post_fx(img, cfg), spec, (fn - 1) / fps)

    if a.out.endswith(".png"):
        frame(a.start).save(a.out)
        print("[post] still", a.out)
        return
    first = frame(a.start)
    W, H = first.size
    tmp = a.out[:-4] + ".part.mp4"
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                          "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
                          "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                          "-g", str(fps), "-r", str(fps), tmp], stdin=subprocess.PIPE)
    p.stdin.write(first.tobytes())
    for fn in range(a.start + 1, a.end + 1):
        p.stdin.write(frame(fn).tobytes())
    p.stdin.close()
    if p.wait() != 0:
        sys.exit("[post] ffmpeg failed")
    os.replace(tmp, a.out)
    print(f"[post] {a.out} frames {a.start}-{a.end}")


if __name__ == "__main__":
    main()
