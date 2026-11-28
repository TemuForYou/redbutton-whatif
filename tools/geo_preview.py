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
import struct
import sys
import types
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
    CAMS[frame] = dict(az=azimuth_deg, el=elev_deg, tgt=tuple(target), scale=scale,
                       lens=getattr(getattr(cam, "data", None), "lens", 50.0), dist=dist, ortho=scale is not None)


K.orbit_key = orbit_key


class _CamData:
    def __init__(self, lens):
        self.lens, self.ortho_scale, self.type = lens, None, "PERSP"


class _Cam:
    def __init__(self, lens):
        self.data = _CamData(lens)


def camera(name="cam", lens=50.0, preset="ORTHO35", ortho_scale=14.5, clip=(0.1, 200.0), target=(0, 0, 1)):
    return _Cam(lens), MagicMock()


K.camera = camera

# ---- external CC0 GLB assets (engine/asset.py needs mathutils; give it a stub and read meshes here)
_mu = types.ModuleType("mathutils")


class _M:
    def __init__(self, *a):
        pass

    @staticmethod
    def Diagonal(v):
        return _M()

    @staticmethod
    def Translation(v):
        return _M()


_mu.Matrix = _M
sys.modules["mathutils"] = _mu
from engine import asset as AT  # noqa: E402


def _glb_geo(rel, height=None, footprint=None):
    path = os.path.join(ROOT, "assets", "city", rel)
    if not os.path.exists(path):
        return None
    data = open(path, "rb").read()
    off, js, binc = 12, None, None
    while off < len(data):
        clen, ctype = struct.unpack_from("<II", data, off)
        chunk = data[off + 8:off + 8 + clen]
        if ctype == 0x4E4F534A:
            js = json.loads(chunk.decode("utf-8"))
        else:
            binc = chunk
        off += 8 + clen
    acc, bvs = js["accessors"], js["bufferViews"]

    def read(ai):
        a = acc[ai]
        bv = bvs[a["bufferView"]]
        base = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[a["type"]]
        fmt = {5126: "f", 5125: "I", 5123: "H", 5121: "B"}[a["componentType"]]
        stride = bv.get("byteStride") or struct.calcsize("<" + fmt * ncomp)
        return [struct.unpack_from("<" + fmt * ncomp, binc, base + i * stride) for i in range(a["count"])]

    g = G.Geo()
    for m in js.get("meshes", []):
        for pr in m.get("primitives", []):
            P = read(pr["attributes"]["POSITION"])
            pts = [(x, -z, y) for x, y, z in P]                 # glTF Y-up -> Blender Z-up
            if "indices" in pr:
                ii = [v[0] for v in read(pr["indices"])]
                faces = [ii[i:i + 3] for i in range(0, len(ii) - 2, 3)]
            else:
                faces = [[i, i + 1, i + 2] for i in range(0, len(pts) - 2, 3)]
            mat = js.get("materials", [{}])[pr.get("material", 0)]
            bc = mat.get("pbrMetallicRoughness", {}).get("baseColorFactor", [0.6, 0.6, 0.6, 1])
            col = AT.nearest(AT._to_srgb(bc))[1]
            g._add(pts, faces, K.M("matte", rgb=tuple(col), rough=0.72))
    if not g.v:
        return None
    xs = [p[0] for p in g.v]
    ys = [p[1] for p in g.v]
    zs = [p[2] for p in g.v]
    s = (height / (max(zs) - min(zs))) if height else 1.0
    cx, cy, z0 = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2, min(zs)
    g.v = [((p[0] - cx) * s, (p[1] - cy) * s, (p[2] - z0) * s) for p in g.v]
    return {"mesh": g, "tris": g.tris, "h": (max(zs) - min(zs)) * s,
            "w": (max(xs) - min(xs)) * s, "d": (max(ys) - min(ys)) * s, "path": rel}


def _load(rel, height=None, footprint=None, name=None):
    return _glb_geo(rel, height, footprint)


def _place(asset, name, x, y, z=0.0, rot_deg=0.0, scale=1.0):
    if asset is None:
        return None
    K.CAPTURE.append((name, asset["mesh"], (x, y, z), (0.0, 0.0, rot_deg)))
    K.STATS["tris"] += asset["tris"]
    return True


AT.load_glb, AT.place, AT.reset_cache = _load, _place, (lambda: None)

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
    c = CAMS[f]
    if c["ortho"]:
        return G.View(c["az"], c["el"], c["tgt"], c["scale"])
    return G.View(c["az"], c["el"], c["tgt"], 50.0, ortho=False, lens=c["lens"], dist=c["dist"])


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
        dep = d @ f + view.dist
        if view.ortho:
            hh = np.full(len(dep), float(view.scale))
        else:
            hh = np.maximum(dep, 1e-3) * 36.0 / view.lens
        sx = (0.5 + (d @ r) / (hh * view.aspect)) * W
        sy = (0.5 - (d @ u) / hh) * H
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
                if zs.min() <= 0.5:          # behind the camera: Blender clips, this preview drops it
                    continue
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
    pre = tuple(K.LAYOUT.get("blocks", {}).keys()) + ("gwanghwamun",)
    is_front = np.vectorize(lambda i: i >= 0 and names[i].startswith(pre))
    for c in (0.3, 0.5, 0.7):
        col = oid[:, int(c * W)]
        fr = np.nonzero([i >= 0 and names[i].startswith(pre) for i in col])[0]
        anyobj = np.nonzero([i >= 0 and not names[i].startswith(("sky_", "cloud_")) for i in col])[0]
        if len(fr) == 0:
            res.append((c, None, None, None))
            continue
        top, bot = fr.min() / H, fr.max() / H
        pure = (anyobj.min() / H) if len(anyobj) else 1.0
        res.append((c, bot - top, top, pure))
    return res


if os.environ.get("RB_DEBUG"):
    _v = cam_at(FRAMES[0])
    for _s in K.LAYOUT.get("crowd", [])[:20]:
        _p = _v.project((_s[0], _s[1], 0.15))
        print(f"[test] spot ({_s[0]:.1f},{_s[1]:.1f}) -> sx {_p[0]:.2f} sy {_p[1]:.3f}")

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
