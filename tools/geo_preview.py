"""Offline check v3 (no Blender). Runs the episode build() with a fake bpy, then:
  - budget: objects / tris / materials, distinct base colours (palette rule)
  - ORTHO z-buffer flat preview of chosen frames (flat colours + one sun term; no textures, no Cycles light)
  - framing: front-row building height %, band above it %, pure-sky rows, measured on screen columns 0.3/0.5/0.7
  - motion: how many falling objects are in the air at each preview frame
  - overlay: post.py layout drawn on the preview, pixels of creature/crowd hidden under the caption box
  - accent area % of the frame
python3 tools/geo_preview.py ep00_test [seed] [--frames 40,215] [--out dir] [--w 540]
NOTE: this checks silhouettes, layout and motion keys only. Node trees, lighting and render time need Blender.
"""
import importlib
import json
import math
import os
import sys
from unittest.mock import MagicMock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def arg(name, default):
    if name in sys.argv:
        i = sys.argv.index(name)
        v = sys.argv[i + 1]
        del sys.argv[i:i + 2]
        return v
    return default


OUT = arg("--out", os.path.join(ROOT, "build", "geo_preview"))
FRAMES = [int(x) for x in arg("--frames", "1,40,215").split(",")]
PW = int(arg("--w", "540"))
os.makedirs(OUT, exist_ok=True)


class Coll(list):
    def __init__(self, kind):
        super().__init__()
        self.kind = kind

    def new(self, name, *a, **k):
        o = MagicMock()
        o.name = name if not any(x.name == name for x in self) else f"{name}.{len(self):03d}"
        o.location = (0, 0, 0)
        self.append(o)
        return o

    def remove(self, o, **k):
        super().remove(o)


bpy = MagicMock()
for kk in ("objects", "meshes", "materials", "cameras", "lights", "worlds"):
    setattr(bpy.data, kk, Coll(kk))
sys.modules["bpy"] = bpy

import numpy as np                      # noqa: E402
from PIL import Image                   # noqa: E402
from engine import kit as K             # noqa: E402
from engine import geo as G             # noqa: E402
from engine import post as P            # noqa: E402

K.CAPTURE = []
CAMS = {}


def orbit_key(cam, tgt, frame, azimuth_deg, elev_deg, dist, target=None, scale=None):
    CAMS[frame] = (azimuth_deg, elev_deg, tuple(target), scale)


K.orbit_key = orbit_key

ep = sys.argv[1] if len(sys.argv) > 1 else "ep00_test"
seed = int(sys.argv[2]) if len(sys.argv) > 2 else None
spec = json.load(open(os.path.join(ROOT, "episodes", ep + ".json"), encoding="utf-8"))
if seed is not None:
    spec["seed"] = seed
K.reset()
mod = importlib.import_module("episodes." + ep)
mod.build(K, spec)
for line in K.LOG:
    print(line)
print("[test]", K.stats_line())
npal, pal = K.palette_report()
print(f"[test] distinct base colours (non-emissive): {npal}")
lim = spec.get("limits", {"objects": 1500, "tris": 300000})
stats = {"objects": len(bpy.data.objects), "tris": K.STATS["tris"], "mats": len(bpy.data.materials), "colours": npal}
if stats["objects"] > lim["objects"] or stats["tris"] > lim["tris"]:
    sys.exit(f"[test] OVER BUDGET {K.stats_line()} limits={lim}")

fps = spec.get("fps", 30)
ground = spec.get("city", {}).get("sidewalk_z", 0.15)
look = spec.get("look", {})
accent = K.hexrgb(look.get("accent_hex", "#E1B86E"))
sky3 = [K.hexrgb(h) for h in look.get("sky", ["#8FB4C9", "#B9D0D8", "#E6E2D2"])]
alt, saz = math.radians(spec["city"].get("sun_alt_deg", 52)), math.radians(spec["city"].get("sun_az_deg", -25))
SUN = np.array([math.sin(saz) * math.cos(alt), -math.cos(saz) * math.cos(alt), math.sin(alt)])


def cam_at(frame):
    f = max(k for k in CAMS if k <= frame)
    az, el, tg, sc = CAMS[f]
    return G.View(az, el, tg, sc)


def pose(name, frame):
    """latest keyed loc/rot/scale at or before frame (dense keys, so step lookup is enough)."""
    d = K.ANIM.get(name)
    if not d:
        return None
    out = [None, None, None]
    for f in sorted(d):
        if f > frame:
            break
        v = d[f]
        for i in range(3):
            if v[i] is not None:
                out[i] = v[i]
    if out == [None, None, None]:
        f0 = min(d)
        out = list(d[f0][:3])
    return out


def mesh_world(name, geo, loc, rot, frame):
    V = np.array(geo.v, float)
    p = pose(name, frame)
    sc = (1, 1, 1)
    if p:
        loc = p[0] or loc
        rot = p[1] or rot
        sc = p[2] or sc
    V = V * np.array(sc, float)
    if tuple(rot) != (0, 0, 0):
        R = np.array(G._rot(tuple(rot)))
        V = V @ R.T
    return V + np.array(loc, float)


def render(frame, W):
    H = int(round(W * 16 / 9))
    view = cam_at(frame)
    f = np.array(view.f)
    zbuf = np.full((H, W), np.inf)
    img = np.zeros((H, W, 3))
    oid = np.full((H, W), -1, int)
    nzb = np.zeros((H, W))
    accb = np.zeros((H, W), bool)
    rows = (np.arange(H) + 0.5) / H
    for i in range(3):                                   # sky gradient, same stops as kit.sky_backdrop
        c = np.interp(rows, [0.0, 0.2, 0.45, 1.0], [sky3[0][i], sky3[1][i], sky3[2][i], sky3[2][i]])
        img[:, :, i] = c[:, None]
    names = []
    for idx, (name, geo, loc, rot) in enumerate(K.CAPTURE):
        names.append(name)
        if name == "sky_backdrop" or name.startswith("shadow_"):
            continue
        Vw = mesh_world(name, geo, loc, rot, frame)
        r, u = np.array(view.r), np.array(view.u)
        d = Vw - np.array(view.t)
        sx = (0.5 + (d @ r) / (view.scale * view.aspect)) * W
        sy = (0.5 - (d @ u) / view.scale) * H
        dep = d @ f
        if sx.max() < 0 or sx.min() > W or sy.max() < 0 or sy.min() > H:
            continue
        for face, mi in zip(geo.f, geo.mi):
            P3 = Vw[face]
            n = np.zeros(3)
            for a in range(len(P3)):
                p0, p1 = P3[a], P3[(a + 1) % len(P3)]
                n += [(p0[1] - p1[1]) * (p0[2] + p1[2]), (p0[2] - p1[2]) * (p0[0] + p1[0]), (p0[0] - p1[0]) * (p0[1] + p1[1])]
            ln = np.linalg.norm(n)
            if ln == 0 or np.dot(n / ln, f) >= 0:
                continue
            n /= ln
            m = geo.slots[mi]
            rgb = np.array(K.PREVIEW_RGB.get(m.name, (255, 0, 255)), float)
            is_acc = tuple(int(v) for v in rgb) == tuple(accent)
            col = rgb * (0.55 + 0.55 * max(0.0, float(np.dot(n, SUN))))
            for t in range(1, len(face) - 1):
                tri = (face[0], face[t], face[t + 1])
                xs, ys, zs = sx[list(tri)], sy[list(tri)], dep[list(tri)]
                x0, x1 = max(0, int(np.floor(xs.min()))), min(W - 1, int(np.ceil(xs.max())))
                y0, y1 = max(0, int(np.floor(ys.min()))), min(H - 1, int(np.ceil(ys.max())))
                if x1 < x0 or y1 < y0:
                    continue
                gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
                den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
                if abs(den) < 1e-9:
                    continue
                w0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den
                w1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
                w2 = 1 - w0 - w1
                inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
                if not inside.any():
                    continue
                z = w0 * zs[0] + w1 * zs[1] + w2 * zs[2]
                zb = zbuf[y0:y1 + 1, x0:x1 + 1]
                upd = inside & (z < zb)
                zb[upd] = z[upd]
                img[y0:y1 + 1, x0:x1 + 1][upd] = np.clip(col, 0, 255)
                oid[y0:y1 + 1, x0:x1 + 1][upd] = idx
                nzb[y0:y1 + 1, x0:x1 + 1][upd] = n[2]
                accb[y0:y1 + 1, x0:x1 + 1][upd] = is_acc
    global NZ, ACC
    NZ, ACC = nzb, accb
    return Image.fromarray(img.astype(np.uint8)), oid, names, view


def measure(oid, names, H, W):
    """building % / band above % / pure sky % on columns 0.3, 0.5, 0.7."""
    res = []
    is_front = np.vectorize(lambda i: i >= 0 and names[i].startswith("front_"))
    for c in (0.3, 0.5, 0.7):
        col = oid[:, int(c * W)]
        fr = np.nonzero([i >= 0 and names[i].startswith("front_") for i in col])[0]
        anyobj = np.nonzero([i >= 0 and not names[i].startswith(("sky_", "cloud_")) for i in col])[0]
        if len(fr) == 0:
            res.append((c, None, None, None))
            continue
        top, bot = fr.min() / H, fr.max() / H
        pure = (anyobj.min() / H) if len(anyobj) else 1.0
        res.append((c, bot - top, top, pure))
    return res


report = {"stats": stats, "frames": {}}
caption_box = None
for fr in FRAMES:
    im, oid, names, view = render(fr, PW)
    H, W = oid.shape
    t = (fr - 1) / fps
    # motion: airborne objects
    air = 0
    tot = 0
    for name in K.ANIM:
        if name.startswith("fall_"):
            tot += 1
            p = pose(name, fr)
            geo = next(g for n, g, l, r in K.CAPTURE if n == name)
            zmin = (mesh_world(name, geo, (0, 0, 0), (0, 0, 0), fr))[:, 2].min()
            if zmin > ground + 0.05:
                air += 1
    # overlay + caption occlusion
    items = P.layout(spec, t, W, H)
    k = W / 1080.0
    hidden = {}
    for kind, oim, x, y, a in items:
        if kind == "caption":
            sub = oid[y:y + oim.height, x:x + oim.width]
            for i in np.unique(sub):
                if i >= 0 and names[i].startswith(("cre", "crowd_", "fall_")):
                    hidden[names[i]] = int((sub == i).sum())
    over = P.overlay(im, spec, t)
    over.save(os.path.join(OUT, f"prev_{fr:04d}.png"))
    im.resize((270, 480), Image.BILINEAR).save(os.path.join(OUT, f"sil_{fr:04d}_270.png"))
    # accent area
    acc_px = 0
    for i in np.unique(oid):
        if i < 0:
            continue
    pix = np.asarray(im).reshape(-1, 3).astype(int)
    acc_px = int(np.all(np.abs(pix - (np.array(accent) * 1.0).astype(int)) < 1, axis=1).sum())
    m = measure(oid, names, H, W)
    vis_crowd = sorted({names[i] for i in np.unique(oid) if i >= 0 and names[i].startswith("crowd_")})
    report["frames"][fr] = {"t": round(t, 3), "airborne": f"{air}/{tot}", "ortho_scale": round(view.scale, 2),
                            "columns": [(c, None if b is None else round(b, 3), None if tp is None else round(tp, 3),
                                         None if ps is None else round(ps, 3)) for c, b, tp, ps in m],
                            "caption_hides_px": hidden, "crowd_visible": len(vis_crowd)}
    print(f"[test] frame {fr} t={t:.2f}s ortho_scale={view.scale:.2f} airborne {air}/{tot} crowd visible {len(vis_crowd)}")
    for c, b, tp, ps in m:
        if b is None:
            print(f"        col {c}: no front-row building")
        else:
            print(f"        col {c}: building {b * 100:.1f}%  band above {tp * 100:.1f}%  pure sky {ps * 100:.1f}%")
    if hidden:
        print(f"        under caption box (px at {W}w): {hidden}")
json.dump(report, open(os.path.join(OUT, "report.json"), "w"), ensure_ascii=False, indent=1)


def v3b_checks(fr):
    """v3b acceptance numbers (춘봉 2026-11-27): per fit column pure sky / roof band, caption band content,
    crates in the target rows, uncut crowd, accent share."""
    im, oid, names, view = render(fr, PW)
    H, W = oid.shape
    nm = lambda i: names[i] if i >= 0 else ""
    out = {"frame": fr}
    cols = spec.get("framing", {}).get("fit_cols", [0.1, 0.3, 0.5, 0.7, 0.9])
    rows = []
    for c in cols:
        col = oid[:, min(W - 1, int(c * W))]
        sky = 0
        for i in col:
            if i < 0 or nm(i).startswith(("sky_", "cloud_")):
                sky += 1
            else:
                break
        roof = int(sum(1 for y, i in enumerate(col) if nm(i).startswith("front_") and NZ[y, min(W - 1, int(c * W))] > 0.5))
        fr_px = [y for y, i in enumerate(col) if nm(i).startswith("front_")]
        rows.append({"col": c, "pure_sky": round(sky / H, 3), "roof_band": round(roof / H, 3),
                     "building": round((max(fr_px) - min(fr_px)) / H, 3) if fr_px else None})
    out["columns"] = rows
    k = W / 1080.0
    y0, y1, x0, x1 = int(970 * k), int(1245 * k), int(160 * k), int(920 * k)
    band = oid[y0:y1, x0:x1]
    tot = band.size
    cls = {"ground": 0, "building": 0, "other": 0}
    for i, cnt in zip(*np.unique(band, return_counts=True)):
        n = nm(i)
        key = "ground" if n.startswith(("ground", "markings", "plinth")) else ("building" if n.startswith("front_") else "other")
        cls[key] += int(cnt)
    out["caption_band"] = {kk: round(v / tot, 3) for kk, v in cls.items()}
    facade_y = min(f[2] for f in K.LAYOUT["blocks"]["front"])
    crates = []
    for i in np.unique(oid):
        n = nm(i)
        if not n.startswith("fall_"):
            continue
        ys, xs = np.nonzero(oid == i)
        if len(ys) < 20 * k * k:
            continue
        p = pose(n, fr)
        crates.append({"name": n, "cy": round(float(ys.mean()) / H, 3), "clear_m": round(facade_y - p[0][1], 2),
                       "z": round(p[0][2], 2)})
    out["crates"] = crates
    out["crates_Y500_900_1920"] = sum(1 for c in crates if 0.26 <= c["cy"] <= 0.47 and c["clear_m"] >= 2.0)
    out["crates_Y500_900_1280"] = sum(1 for c in crates if 0.39 <= c["cy"] <= 0.70 and c["clear_m"] >= 2.0)
    people = 0
    for i in np.unique(oid):
        n = nm(i)
        if not n.startswith("crowd_"):
            continue
        ys, xs = np.nonzero(oid == i)
        g = next(gg for nn, gg, l, r in K.CAPTURE if nn == n)
        if ys.max() < H - 2 and xs.min() > 1 and xs.max() < W - 2 and 0.2 <= xs.mean() / W <= 0.8 and ys.mean() / H > 0.66:
            people += 1
    out["crowd_bottom_centre_uncut"] = people
    out["accent_pct"] = round(100.0 * ACC.sum() / ACC.size, 2)
    return out


if "--v3b" in sys.argv or os.environ.get("RB_V3B"):
    pass
for fr in FRAMES:
    r = v3b_checks(fr)
    print("[v3b] frame", fr, json.dumps({k: v for k, v in r.items() if k != "crates"}, ensure_ascii=False))
    print("[v3b]   crates", [(c["name"][5:7], c["cy"], c["clear_m"]) for c in r["crates"]])
print("[test] wrote", OUT)
