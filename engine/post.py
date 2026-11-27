"""Post (system python3 + numpy + pillow): distance fog band, bloom, vignette, 2D overlay, encode.
python3 engine/post.py --ep ep00_test --frames build/frames --start 1 --end 38 --out out/chunk_000.mp4
python3 engine/post.py --ep ep00_test --frames build/frames --start 40 --end 40 --out out/still.png
python3 engine/post.py --ep ep00_test --check            # print slot boxes for every frame, fail on safe-zone breaks

Master v2 §10: all text is drawn here (Pillow + Noto Sans CJK), never in Blender or ffmpeg.
Layout is designed on 1080x1920 and scaled to the frame width. Four slots inside the safe zone X 90-990 / Y 270-1245:
  badge  : top-left X 90 / Y 270, h <= 46, w <= 300, 40 px bold, radius 14, outline 2 px
  HUD    : right of the badge (+18) or X 90 / Y 270, h <= 46, number 48 px, label 30 px, chip #0B1220 62 %
  card   : centre X 540 / Y 370 (400 if the HUD wraps), w <= 720, number 104 px #FFD628, text 44 px, bg 62 %, radius 20
  caption: centre, top Y 970, never below 1245, 56 px, <= 2 lines, <= 16 chars/line (15-16 -> 2 lines), box <= 760 px,
           pad 18, outline 3 px #17202A, box #131922 82 %, radius 20, line gap +10 px, enter 6 F ease-out, exit 5 F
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
SAFE = (90, 270, 990, 1245)
GAP = 18
_FC = {}
WARN = []

# Reference (hypothesis.kr) overlay: serif everywhere, no boxes. The runner only installs fonts-noto-cjk, so the
# OFL Nanum Myeongjo files travel with the repo and are the first choice; Noto Serif CJK / distro Nanum follow.
SERIF_CANDIDATES = [
    os.path.join(ROOT, "assets", "fonts", "NanumMyeongjo-Bold.ttf"),
    os.path.join(ROOT, "assets", "fonts", "NanumMyeongjo-Regular.ttf"),
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    "/usr/share/fonts/truetype/nanum/NanumMyeongjoBold.ttf",
    "/usr/share/fonts/truetype/nanum/NanumMyeongjo.ttf",
]
_SERC = {}


def warn(msg):
    if msg not in WARN:
        WARN.append(msg)
        print("[post] WARNING " + msg, flush=True)


def font_path():
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            return p
    hits = glob.glob("/usr/share/fonts/**/NotoSansCJK*Bold*.tt[cf]", recursive=True)
    if hits:
        return hits[0]
    sys.exit("[post] Korean font not found. apt-get install fonts-noto-cjk")


def font(size):
    size = max(8, int(round(size)))
    if size not in _FC:
        p = font_path()
        idx = 1 if p.endswith(".ttc") else 0      # ttc index 1 = KR
        _FC[size] = ImageFont.truetype(p, size, index=idx)
    return _FC[size]


def serif_path():
    for p in SERIF_CANDIDATES:
        if os.path.exists(p):
            return p
    hits = glob.glob("/usr/share/fonts/**/NotoSerifCJK*Bold*.tt[cf]", recursive=True) + \
        glob.glob("/usr/share/fonts/**/NanumMyeongjo*.tt[cf]", recursive=True)
    if hits:
        return hits[0]
    warn("serif font not found (assets/fonts/NanumMyeongjo-*.ttf); falling back to the sans face")
    return font_path()


def sfont(size):
    size = max(8, int(round(size)))
    if size not in _SERC:
        p = serif_path()
        idx = 1 if p.endswith(".ttc") else 0      # ttc index 1 = KR
        _SERC[size] = ImageFont.truetype(p, size, index=idx)
    return _SERC[size]


def hexrgb(h, a=255):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (a,)


def smooth(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def ease_out(x):
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


# ---------------------------------------------------------------- image post
def post_fx(img, cfg, look=None):
    look = look or {}
    a = np.asarray(img, dtype=np.float32) / 255.0
    a = np.clip(a * cfg.get("exposure", 1.0), 0, 1)
    h, w = a.shape[:2]
    if cfg.get("fog", False):                    # §7-5: no Volume. Top band, strongest at the top edge.
        fp = look.get("fog_pct", (5, 10))
        fmax = min(0.18, max(fp) / 100.0)
        band = cfg.get("fog_band", 0.40)
        col = np.array(hexrgb(look.get("fog_hex", "#DCE3E2"))[:3], np.float32) / 255.0
        rows = np.arange(h, dtype=np.float32) / h
        wgt = (fmax * np.clip(1.0 - rows / band, 0, 1))[:, None, None]
        a = a * (1 - wgt) + col[None, None, :] * wgt
    b = cfg.get("bloom", 0.0)
    if b > 0:
        lum = a @ np.array([0.2126, 0.7152, 0.0722], np.float32)
        thr = cfg.get("bloom_threshold", 0.8)
        mask = np.clip((lum - thr) / (1 - thr), 0, 1)[..., None]
        hi = Image.fromarray((a * mask * 255).astype(np.uint8)).resize((max(1, w // 4), max(1, h // 4)), Image.BILINEAR)
        hi = hi.filter(ImageFilter.GaussianBlur(w / 160)).resize((w, h), Image.BILINEAR)
        a = 1 - (1 - a) * (1 - np.asarray(hi, np.float32) / 255.0 * b * 2.2)
    v = cfg.get("vignette", 0.0)
    if v > 0:
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        r = np.sqrt(((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2) / 1.414
        a = a * (1 - v * np.clip(r - 0.35, 0, 1)[..., None] * 1.6)
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))


# ---------------------------------------------------------------- text helpers (all sizes in 1080-space px * k)
def glyph(s, size, fill, stroke=0, stroke_fill=(23, 32, 42, 255)):
    """tight RGBA image of a string (ink box incl. stroke)."""
    f = font(size)
    d = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
    l, t, r, b = d.textbbox((0, 0), s, font=f, stroke_width=stroke)
    im = Image.new("RGBA", (max(1, r - l), max(1, b - t)), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((-l, -t), s, font=f, fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)
    return im


def text_w(s, size, stroke=0):
    d = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
    l, t, r, b = d.textbbox((0, 0), s, font=font(size), stroke_width=stroke)
    return r - l


def line_height(size):
    d = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
    l, t, r, b = d.textbbox((0, 0), "가나다Ag", font=font(size))
    return b - t


def sglyph(s, size, fill, shadow=None, shadow_fill=(0, 0, 0, 204)):
    """tight RGBA image of a serif string. Optional HARD shadow (dx, dy) px, no blur, drawn first."""
    f = sfont(size)
    d = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
    l, t, r, b = d.textbbox((0, 0), s, font=f)
    dx, dy = (shadow or (0, 0))
    dx, dy = max(0, int(dx)), max(0, int(dy))
    im = Image.new("RGBA", (max(1, r - l + dx), max(1, b - t + dy)), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    if dx or dy:
        dr.text((-l + dx, -t + dy), s, font=f, fill=shadow_fill)
    dr.text((-l, -t), s, font=f, fill=fill)
    return im


def stext_w(s, size):
    d = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
    l, t, r, b = d.textbbox((0, 0), s, font=sfont(size))
    return r - l


def swrap(s, size, maxw):
    """greedy wrap at spaces, dropping the space; a word wider than maxw goes on its own line."""
    out = []
    for para in s.split("\n"):
        cur = ""
        for word in para.split(" "):
            cand = (cur + " " + word).strip()
            if not cur or stext_w(cand, size) <= maxw:
                cur = cand
            else:
                out.append(cur)
                cur = word
        out.append(cur)
    return [ln for ln in out if ln]


def serif_block(lines, size, color=(255, 255, 255, 255), shadow=(2, 3), gap_ratio=0.30):
    """centred lines in one RGBA block with a HARD shadow (offset, blur 0): the alpha silhouette is stamped first."""
    ims = [sglyph(ln, size, (255, 255, 255, 255)) for ln in lines]
    lh = max(i.height for i in ims)
    gap = int(round(size * gap_ratio))
    w = max(i.width for i in ims)
    h = lh + (len(ims) - 1) * (lh + gap)
    body = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for n, i in enumerate(ims):
        body.alpha_composite(i, ((w - i.width) // 2, n * (lh + gap) + (lh - i.height)))
    sx, sy = int(shadow[0]) if shadow else 0, int(shadow[1]) if shadow else 0
    out = Image.new("RGBA", (w + max(0, sx), h + max(0, sy)), (0, 0, 0, 0))
    if sx or sy:                                     # hard shadow: same alpha, black, no blur
        sh = Image.new("RGBA", body.size, (0, 0, 0, 255))
        sh.putalpha(body.getchannel("A"))
        out.alpha_composite(sh, (max(0, sx), max(0, sy)))
    col = Image.new("RGBA", body.size, tuple(color))
    col.putalpha(body.getchannel("A"))
    out.alpha_composite(col, (0, 0))
    return out


def tabular(s, size, fill, k):
    """digits in fixed-width cells so a counting number never shifts (tabular figures)."""
    cell = max(text_w(c, size) for c in "0123456789")
    parts = []
    for c in s:
        parts.append(glyph(c, size, fill))
    w = sum(cell if c.isdigit() else p.width for c, p in zip(s, parts)) + max(0, len(s) - 1) * int(2 * k)
    h = max(p.height for p in parts) if parts else 1
    im = Image.new("RGBA", (max(1, w), max(1, h)), (0, 0, 0, 0))
    x = 0
    for c, p in zip(s, parts):
        cw = cell if c.isdigit() else p.width
        im.alpha_composite(p, (x + (cw - p.width) // 2, h - p.height))
        x += cw + int(2 * k)
    return im


def rounded(w, h, r, fill, outline=None, width=0):
    im = Image.new("RGBA", (max(1, int(w)), max(1, int(h))), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius=int(r), fill=fill,
                                         outline=outline, width=int(width))
    return im


def with_alpha(im, a):
    if a >= 0.999:
        return im
    im = im.copy()
    im.putalpha(im.getchannel("A").point(lambda v: int(v * a)))
    return im


# ---------------------------------------------------------------- slots
def make_badge(s, k):
    size = 40
    t = glyph(s, size * k, (255, 255, 255, 255))
    h = int(46 * k)
    w = t.width + int(28 * k)
    if w > 300 * k:
        size = 40
        t = glyph(s, size * k, (255, 255, 255, 255))
        w = min(int(300 * k), t.width + int(24 * k))
        if t.width + int(24 * k) > 300 * k:
            warn(f"badge text too wide: {s}")
    im = rounded(w, h, 14 * k, hexrgb("#0B1220", 158), (255, 255, 255, 220), max(1, round(2 * k)))
    im.alpha_composite(t, ((w - t.width) // 2, (h - t.height) // 2))
    return im


def hud_value(item, t, fps, count_frames=8):
    """value of one HUD item at time t. times: len == steps -> one step per time; 2 times -> linear ramp."""
    a, b = item.get("from", 0), item.get("to", 0)
    ts = item.get("times", [])
    steps = abs(b - a)
    if len(ts) == 2 and steps != 2:
        u = (t - ts[0]) / max(1e-3, ts[1] - ts[0])
        return a + (b - a) * min(max(u, 0.0), 1.0)
    v = float(a)
    n = max(1, len(ts))
    inc = (b - a) / n
    for tt in ts:
        u = (t - tt) * fps / count_frames                          # 6-10 frame count-up per change
        v += inc * ease_out(u)
    return v


def fmt_value(item, v):
    if item.get("fmt") == "1f":
        s = f"{v:.1f}"
    else:
        s = f"{int(round(v)) if abs(v - round(v)) < 1e-6 else int(v)}"
    return s


def make_hud(spec_hud, t, fps, k):
    """one chip, items side by side: label 30 px, value 48 px tabular, unit 30 px, 18 px between items."""
    num = spec_hud.get("size", 48)
    lab = spec_hud.get("label_size", 30)
    parts = []
    for it in spec_hud.get("items", []):
        v = hud_value(it, t, fps, spec_hud.get("count_frames", 8))
        L = glyph(it.get("label", ""), lab * k, (220, 226, 236, 255))
        N = tabular(fmt_value(it, v), num * k, (255, 255, 255, 255), k)
        U = glyph(it.get("unit", ""), lab * k, (220, 226, 236, 255)) if it.get("unit") else None
        parts.append((L, N, U))
    if not parts:
        return None
    pad, gap_in = int(16 * k), int(8 * k)
    h = int(46 * k)
    w = pad * 2 + sum(L.width + gap_in + N.width + ((int(4 * k) + U.width) if U else 0) for L, N, U in parts) \
        + int(GAP * k) * (len(parts) - 1)
    im = rounded(w, h, 20 * k, hexrgb("#0B1220", 158))
    x = pad
    base = (h + max(N.height for _, N, _ in parts)) // 2           # common baseline for numbers
    for L, N, U in parts:
        im.alpha_composite(L, (x, base - L.height))
        x += L.width + gap_in
        im.alpha_composite(N, (x, base - N.height))
        x += N.width
        if U:
            x += int(4 * k)
            im.alpha_composite(U, (x, base - U.height))
            x += U.width
        x += int(GAP * k)
    return im


def make_card(big, small, k):
    b = glyph(big, 104 * k, (255, 214, 40, 255), stroke=max(1, round(3 * k)))
    s = glyph(small, 44 * k, (255, 255, 255, 255)) if small else None
    padx, pady, mid = int(32 * k), int(20 * k), int(10 * k)
    w = min(int(720 * k), max(b.width, s.width if s else 0) + 2 * padx)
    if max(b.width, s.width if s else 0) + 2 * padx > 720 * k:
        warn(f"card wider than 720 px: {big} / {small}")
    h = b.height + (s.height + mid if s else 0) + 2 * pady
    im = rounded(w, h, 20 * k, hexrgb("#0B1220", 158))
    im.alpha_composite(b, ((w - b.width) // 2, pady))
    if s:
        im.alpha_composite(s, ((w - s.width) // 2, pady + b.height + mid))
    return im


def wrap_caption(s, cap, k):
    """<= 14 chars and fits 760-36 px -> 1 line; else split at the space nearest the middle (2 lines max)."""
    mx = cap.get("max_chars", 16)
    size = cap.get("size", 56)
    inner = cap.get("max_width", 760) - 2 * cap.get("pad", 18)
    if len(s) <= 14 and text_w(s, size, cap.get("outline", 3)) <= inner:
        lines = [s]
    else:
        sp = [i for i, c in enumerate(s) if c == " "]
        if sp:
            i = min(sp, key=lambda i: abs(i - len(s) / 2))
            lines = [s[:i], s[i + 1:]]
        else:
            lines = [s[:len(s) // 2], s[len(s) // 2:]]
    if len(lines) > cap.get("max_lines", 2) or any(len(ln) > mx for ln in lines):
        warn(f"caption over {mx} chars/line or {cap.get('max_lines', 2)} lines: {s}")
    for ln in lines:
        if text_w(ln, size, cap.get("outline", 3)) > inner:
            warn(f"caption line wider than {inner} px at {size} px: {ln}")
    return lines


def make_caption(s, cap, k):
    size = cap.get("size", 56)
    pad = cap.get("pad", 18)
    lines = wrap_caption(s, cap, k)
    stroke = max(1, round(cap.get("outline", 3) * k))
    gl = [glyph(ln, size * k, (255, 255, 255, 255), stroke, hexrgb(cap.get("outline_hex", "#17202A"))) for ln in lines]
    lh = line_height(size * k) + stroke * 2
    adv = lh + int(10 * k)
    w = min(int(cap.get("max_width", 760) * k), max(g.width for g in gl) + int(2 * pad * k))
    h = lh + adv * (len(gl) - 1) + int(2 * pad * k)
    im = rounded(w, h, cap.get("radius", 20) * k, hexrgb(cap.get("box_hex", "#131922"), int(255 * cap.get("box_alpha", 0.82))))
    y = int(pad * k)
    for g in gl:
        im.alpha_composite(g, ((w - g.width) // 2, y + (lh - g.height) // 2))
        y += adv
    return im


# ---------------------------------------------------------------- reference HUD (label / value / elapsed)
def hud_beat(hud, t):
    """the beat whose start is the latest one at or before t (a flash frame belongs to the NEW beat)."""
    cur = None
    for b in hud.get("beats", []):
        if t >= float(b.get("start", 0.0)) - 1e-9:
            cur = b
    return cur


def split_value(v):
    """'1,325km/h' -> ('1,325', 'km/h'): the trailing non-numeric part is the unit, set smaller (reference HUD)."""
    i = len(v)
    while i > 0 and not (v[i - 1].isdigit() or v[i - 1] in ",."):
        i -= 1
    return (v, "") if i == 0 else (v[:i], v[i:])


def make_hud_left(beat, hud, k):
    """left-top 2-tier block: dot 8 px + label 22 px above the big value 65 px serif in cream, unit 32 px.
    Hard shadow (2,3) px so white type stays legible over the sky. No box. Fits hud.left.region_px = x0,y0,x1,y1."""
    L = hud.get("left", {})
    lab_px = L.get("label_px", 22)
    val_px = L.get("value_px", 65)
    uni_px = L.get("unit_px", 32)
    dot = int(round(L.get("dot_px", 8) * k))
    gap_dot = int(round(10 * k))
    gap_v = int(round(14 * k))
    sh = tuple(L.get("shadow", (2, 3)))
    shk = (int(round(sh[0] * k)), int(round(sh[1] * k))) if any(sh) else None
    shf = hexrgb(L.get("shadow_hex", "#000000"), int(255 * L.get("shadow_alpha", 0.8)))
    col = hexrgb(L.get("label_color", "#FFFFFF"))
    vcol = hexrgb(L.get("value_color", "#EDDEBA"))
    num, unit = split_value(beat.get("value", ""))
    lab = sglyph(beat.get("label", ""), lab_px * k, col, shk, shf)
    vn = sglyph(num, val_px * k, vcol, shk, shf)
    vu = sglyph(unit, uni_px * k, vcol, shk, shf) if unit else None
    vw = vn.width + ((int(4 * k) + vu.width) if vu else 0)
    w = max(dot + gap_dot + lab.width, vw)
    h = lab.height + gap_v + vn.height
    im = Image.new("RGBA", (max(1, w), max(1, h)), (0, 0, 0, 0))
    dot_cy = lab.height // 2
    ImageDraw.Draw(im).ellipse((0, dot_cy - dot // 2, dot - 1, dot_cy + dot // 2 - 1),
                               fill=hexrgb(L.get("dot_color", "#FFFFFF")))
    im.alpha_composite(lab, (dot + gap_dot, 0))
    im.alpha_composite(vn, (0, lab.height + gap_v))
    if vu:                                       # unit sits on the number's baseline
        im.alpha_composite(vu, (vn.width + int(4 * k), lab.height + gap_v + vn.height - vu.height))
    return im


def make_hud_right(hud, t, total, k):
    """top-right elapsed: `경과 mm:ss / mm:ss` at 15 px, right edge inset by margin_px."""
    R = hud.get("right", {})
    fmt = R.get("format", "경과 {elapsed} / {total}")
    mmss = lambda s: f"{int(s) // 60:02d}:{int(s) % 60:02d}"
    s = fmt.format(elapsed=mmss(max(0.0, t)), total=mmss(total))
    return sglyph(s, R.get("font_px", 15) * k, hexrgb(R.get("color", "#FFFFFF")))


def make_subtitle(s, cap, k):
    """box-less serif subtitle: 51 px white, hard shadow (2,3) px, <= max_width 793 px, block centred in the band."""
    size = cap.get("size", 51)
    maxw = cap.get("max_width", 793)
    lines = swrap(s, size * k, maxw * k)
    if len(lines) > cap.get("max_lines", 3):
        warn(f"subtitle over {cap.get('max_lines', 3)} lines: {s}")
    for ln in lines:
        if stext_w(ln, size * k) > maxw * k + 0.5:
            warn(f"subtitle line wider than {maxw:.0f} px: {ln}")
    im = serif_block(lines, size * k, (255, 255, 255, 255),
                     tuple(int(round(v * k)) for v in cap.get("shadow", (2, 3))))
    band = cap.get("band", [cap.get("y", 970), cap.get("y_max", 1245)])
    y = (band[0] + band[1]) / 2.0 * k - im.height / 2.0
    return im, y


_CACHE = {}


def cached(key, fn):
    if key not in _CACHE:
        _CACHE[key] = fn()
    return _CACHE[key]


def layout(spec, t, W, H):
    """returns list of (kind, image, x, y, alpha) in output pixels + box list in 1080-space for checks."""
    k = W / 1080.0
    fps = spec.get("fps", 30)
    cap = dict(spec.get("caption", {}))
    out = []
    badge_right = None
    for b in spec.get("badges", []):
        if not (b["start"] <= t < b["end"]):
            continue
        a = min(smooth((t - b["start"]) / 0.2), smooth((b["end"] - t) / 0.2))
        im = cached(("badge", b["text"], W), lambda: make_badge(b["text"], k))
        badge_right = SAFE[0] * k + im.width          # reserve the slot even while fading in: HUD never jumps
        if a > 0:
            out.append(("badge", im, int(SAFE[0] * k), int(SAFE[1] * k), a))
    hud = spec.get("hud")
    hud_h = 0
    if hud and hud.get("mode") == "ref":
        beat = hud_beat(hud, t)
        if beat is not None:
            L, R = hud.get("left", {}), hud.get("right", {})
            left = make_hud_left(beat, hud, k)
            out.append(("hud_left", left, int(L.get("x", 81) * k), int(L.get("y", 77) * k), 1.0))
            right = make_hud_right(hud, t, spec["duration"], k)
            out.append(("hud_right", right, int(W - right.width - R.get("margin_px", 60) * k),
                        int(R.get("y", 77) * k), 1.0))
    elif hud and hud.get("items"):
        im = make_hud(hud, t, fps, k)
        x = (badge_right + GAP * k) if badge_right is not None else hud.get("x", SAFE[0]) * k
        if x + im.width > SAFE[2] * k:                                    # no room: second row under the badge
            x, y = hud.get("x", SAFE[0]) * k, (SAFE[1] + 46 + 6) * k
            hud_h = 2
        else:
            y = hud.get("y", SAFE[1]) * k
        out.append(("hud", im, int(x), int(y), 1.0))
    card_y = (400 if hud_h == 2 else 370) * k
    for c in spec.get("cards", []):
        if not (c["start"] <= t < c["end"]):
            continue
        a = min(smooth((t - c["start"]) / 0.22), smooth((c["end"] - t) / 0.22))
        pop = 0.92 + 0.08 * ease_out((t - c["start"]) / 0.22)
        im = cached(("card", c["big"], c.get("small"), W), lambda: make_card(c["big"], c.get("small"), k))
        if pop < 0.999:
            im = im.resize((max(1, int(im.width * pop)), max(1, int(im.height * pop))), Image.BICUBIC)
        out.append(("card", im, int(W / 2 - im.width / 2), int(card_y + (1 - pop) * 20 * k), a))
    lines = spec.get("timeline", {}).get("lines") or spec.get("lines", [])
    if not spec.get("lines"):        # stale build/timeline.json from another episode must not leak captions
        lines = []
    ef, xf = cap.get("enter_f", 6), cap.get("exit_f", 5)
    for ln in lines:
        if not ln.get("cap"):
            continue
        st, en = ln["start"], ln["end"]
        if en - st < cap.get("min_sec", 1.5) - 1e-6:
            warn(f"caption shorter than {cap.get('min_sec', 1.5)} s: {ln['cap']}")
        if not (st <= t < en):
            continue
        fin = (t - st) * fps / ef
        fout = (en - t) * fps / xf
        a = min(ease_out(fin), min(1.0, fout))
        if cap.get("font") == "serif" or cap.get("box_opacity", 1) == 0:      # reference mode: no box, serif, hard shadow
            im, y = cached(("sub", ln["cap"], W), lambda: make_subtitle(ln["cap"], cap, k))
            out.append(("caption", im, int(W / 2 - im.width / 2), int(y), a))
            continue
        slide = (1 - ease_out(fin)) * 14 * k
        im = cached(("cap", ln["cap"], W), lambda: make_caption(ln["cap"], cap, k))
        y = cap.get("y", 970) * k + slide
        out.append(("caption", im, int(W / 2 - im.width / 2), int(y), a))
    return out


def check_boxes(items, k, spec):
    """safe zone, caption floor, 18 px gaps between slots. Returns list of problems (1080-space).
    In reference mode (`hud.mode == "ref"`) the HUD sits above the platform safe zone by design, so its own
    region is checked instead: left block inside region_px (x, y, w, h), right elapsed inside X 40-1040 / Y 30-200,
    and the box-less subtitle inside the caption band and 793 px."""
    cap = spec.get("caption", {})
    hud = spec.get("hud") or {}
    ref = hud.get("mode") == "ref"
    band = cap.get("band") or [cap.get("y", 970), cap.get("y_max", 1245)]
    probs, boxes = [], []
    for kind, im, x, y, a in items:
        bx = (x / k, y / k, (x + im.width) / k, (y + im.height) / k)
        if ref and kind == "hud_left":
            rx, ry, rx1, ry1 = hud.get("left", {}).get("region_px", [81, 77, 360, 422])
            if bx[0] < rx - 0.5 or bx[1] < ry - 0.5 or bx[2] > rx1 + 0.5 or bx[3] > ry1 + 0.5:
                probs.append(f"hud_left outside region {tuple(round(v) for v in bx)} (x {rx}-{rx1} / y {ry}-{ry1})")
            continue
        if ref and kind == "hud_right":
            if bx[0] < 40 - 0.5 or bx[2] > 1040 + 0.5 or bx[1] < 30 - 0.5 or bx[3] > 200 + 0.5:
                probs.append(f"hud_right outside X 40-1040 / Y 30-200 {tuple(round(v) for v in bx)}")
            continue
        if ref and kind == "caption":
            if bx[1] < band[0] - 0.5 or bx[3] > band[1] + 0.5 \
                    or bx[2] - bx[0] > cap.get("max_width", 793) + 0.5 \
                    or bx[0] < 90 - 0.5 or bx[2] > 990 + 0.5:
                probs.append(f"subtitle outside band {tuple(round(v) for v in bx)} / Y {band[0]}-{band[1]}")
            continue
        boxes.append((kind, bx))
        if bx[0] < SAFE[0] - 0.5 or bx[2] > SAFE[2] + 0.5 or bx[1] < SAFE[1] - 0.5 or bx[3] > SAFE[3] + 0.5:
            probs.append(f"{kind} outside safe zone {tuple(round(v) for v in bx)}")
        if kind == "caption" and (bx[3] > cap.get("y_max", 1245) + 0.5 or bx[2] - bx[0] > cap.get("max_width", 760) + 0.5):
            probs.append(f"caption box {tuple(round(v) for v in bx)} breaks 760 px / Y 1245")
        if kind in ("badge", "hud") and bx[3] - bx[1] > 46.5:
            probs.append(f"{kind} taller than 46 px")
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            (ka, a), (kb, b) = boxes[i], boxes[j]
            if a[0] < b[2] + GAP - 0.5 and b[0] < a[2] + GAP - 0.5 and a[1] < b[3] + GAP - 0.5 and b[1] < a[3] + GAP - 0.5:
                dx = max(b[0] - a[2], a[0] - b[2])
                dy = max(b[1] - a[3], a[1] - b[3])
                if max(dx, dy) < GAP - 0.5:
                    probs.append(f"{ka}/{kb} closer than {GAP} px")
    return probs, boxes


def overlay(img, spec, t):
    W, H = img.size
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for kind, im, x, y, a in layout(spec, t, W, H):
        lay.alpha_composite(with_alpha(im, a), (max(0, x), max(0, y)))
    out = img.convert("RGBA")
    out.alpha_composite(lay)
    return out.convert("RGB")


# ---------------------------------------------------------------- flash (1-frame white transition)
def flash_frames(spec):
    """frame numbers that get the flash: `at_sec` -> 1 + round(sec * fps) (3.5 s @30 = frame 106).
    `frames` is the flash LENGTH in frames (reference: exactly 1 = 33 ms)."""
    fl = spec.get("flash") or {}
    fps = spec.get("fps", 30)
    n = max(1, int(fl.get("frames", 1)))
    out = set()
    for sec in fl.get("at_sec", []):
        f0 = 1 + int(round(float(sec) * fps))
        out.update(range(f0, f0 + n))
    return out


def apply_flash(img, spec, fn, frames=None):
    """blend the WHOLE composed frame (world + HUD + subtitle) towards white so the mean Rec.709 luma is
    exactly `target_luma` (reference: 210). Uniform blend keeps hue/luma linear, so the result is exact."""
    fl = spec.get("flash") or {}
    frames = flash_frames(spec) if frames is None else frames
    if fn not in frames:
        return img
    target = min(1.0, max(0.0, float(fl.get("target_luma", 210)) / 255.0))
    col = np.array(hexrgb(fl.get("color", "#FFFFFF"))[:3], np.float32) / 255.0
    a = np.asarray(img, np.float32) / 255.0
    w = np.array([0.2126, 0.7152, 0.0722], np.float32)
    y = float((a @ w).mean())
    tc = float(col @ w)
    alpha = 1.0 if y >= target or tc <= y else (target - y) / (tc - y)
    out = a * (1.0 - alpha) + col[None, None, :] * alpha
    print(f"[post] flash frame {fn}: luma {y * 255:.1f} -> {(out @ w).mean() * 255:.1f} (alpha {alpha:.3f})", flush=True)
    return Image.fromarray((np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8))


def load_spec(ep):
    with open(os.path.join(ROOT, "episodes", ep + ".json"), encoding="utf-8") as f:
        spec = json.load(f)
    tl = os.path.join(ROOT, "build", "timeline.json")
    if os.path.exists(tl):
        with open(tl, encoding="utf-8") as f:
            spec["timeline"] = json.load(f)
    return spec


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ep", required=True)
    ap.add_argument("--frames")
    ap.add_argument("--start", type=int)
    ap.add_argument("--end", type=int)
    ap.add_argument("--out")
    ap.add_argument("--check", action="store_true", help="check slot boxes on every frame at 1080x1920 and exit")
    a = ap.parse_args()
    spec = load_spec(a.ep)
    fps = spec.get("fps", 30)
    if a.check:
        n = int(round(spec["duration"] * fps))
        bad = {}
        for fn in range(1, n + 1):
            probs, _ = check_boxes(layout(spec, (fn - 1) / fps, 1080, 1920), 1.0, spec)
            for p in probs:
                bad.setdefault(p, fn)
        for p, fn in bad.items():
            print(f"[post] FAIL frame {fn}: {p}")
        print(f"[post] check {n} frames, {len(bad)} problems, {len(WARN)} warnings")
        sys.exit(1 if bad else 0)
    cfg = spec.get("post", {})
    look = spec.get("look", {})
    fl_frames = flash_frames(spec)
    if fl_frames:
        print(f"[post] flash frames {sorted(fl_frames)} ({len(fl_frames)} frame each, target luma "
              f"{(spec.get('flash') or {}).get('target_luma', 210)})", flush=True)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)

    def frame(fn):
        p = os.path.join(a.frames, f"f_{fn:04d}.png")
        img = Image.open(p).convert("RGB")
        img = overlay(post_fx(img, cfg, look), spec, (fn - 1) / fps)
        return apply_flash(img, spec, fn, fl_frames)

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
                          # -bf 0: no B-frames. A 1-frame white flash is exactly what B-frame reordering + bidirectional
                          # prediction smears away; with no B-frames every frame is coded I/P and the flash goes out whole.
                          "-g", str(fps), "-bf", "0", "-r", str(fps), tmp], stdin=subprocess.PIPE)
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
