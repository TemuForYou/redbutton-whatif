"""Offline geometry check (no Blender needed).
python3 tools/geo_preview.py ep00_test [seed] [--out dir]
- runs the episode build() with a fake bpy
- prints objects / tris / mats and fails if over budget (1,500 objects, 300k tris)
- paints flat-colour previews (frames 1, 60, 240 + overview) from the generated meshes
  NOTE: preview only checks silhouettes/layout/face winding. Textures and lighting need Blender.
  Very large ground faces may not draw in the preview; that is a preview limitation only.
"""
import sys, json, math, types, importlib
from unittest.mock import MagicMock
import os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
OUT = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else os.path.join(ROOT, "build", "geo_preview")
os.makedirs(OUT, exist_ok=True)
sys.argv = [a for i, a in enumerate(sys.argv) if a != "--out" and (i == 0 or sys.argv[i - 1] != "--out")]

class Coll(list):
    def __init__(self, kind): super().__init__(); self.kind = kind
    def new(self, name, *a, **k):
        o = MagicMock(); o.name = f"{name}" if not any(x.name == name for x in self) else f"{name}.{len(self):03d}"
        o.location = (0, 0, 0); self.append(o); return o
    def remove(self, o, **k): super().remove(o)

bpy = MagicMock()
for k in ("objects", "meshes", "materials", "cameras", "lights", "worlds"):
    setattr(bpy.data, k, Coll(k))
sys.modules["bpy"] = bpy
from engine import kit as K
K.CAPTURE = []
last = {}
orig_key_loc = K.key_loc
def key_loc(ob, frame, loc):
    last.setdefault(ob.name, {})[frame] = tuple(loc)
K.key_loc = key_loc
K.key_rot = lambda ob, f, r: None
cams = {}
def orbit_key(cam, tgt, frame, azimuth_deg, elev_deg, dist, target=None):
    a, e = math.radians(azimuth_deg), math.radians(elev_deg)
    tx, ty, tz = target
    cams[frame] = ((tx + dist*math.cos(e)*math.sin(a), ty - dist*math.cos(e)*math.cos(a), tz + dist*math.sin(e)), target)
K.orbit_key = orbit_key

ep = sys.argv[1] if len(sys.argv) > 1 else "ep00_test"
seed = int(sys.argv[2]) if len(sys.argv) > 2 else None
spec = json.load(open(os.path.join(ROOT, "episodes", ep + ".json"), encoding="utf-8"))
if seed is not None: spec["seed"] = seed
K.reset()
mod = importlib.import_module("episodes." + ep)
mod.build(K, spec)
print("[test]", K.stats_line(), "captured meshes:", len(K.CAPTURE))
lim = spec.get("limits", {"objects": 1500, "tris": 300000})
if len(bpy.data.objects) > lim["objects"] or K.STATS["tris"] > lim["tris"]:
    sys.exit(f"[test] OVER BUDGET {K.stats_line()} limits={lim}")
json.dump({"objects": len(bpy.data.objects), "tris": K.STATS["tris"], "mats": len(bpy.data.materials)},
          open(os.path.join(OUT, "stats.json"), "w"))

# ---------------- flat preview painter (Blender coords, uses our face winding for culling)
import numpy as np
from PIL import Image, ImageDraw
def render(frame, out, W=540, H=960, lens=28):
    eye, tgt = cams[max(f for f in cams if f <= frame)]
    eye, tgt = np.array(eye), np.array(tgt)
    fwd = tgt - eye; fwd /= np.linalg.norm(fwd)
    right = np.cross(fwd, [0, 0, 1]); right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    fpx = lens / 36.0 * W  # sensor width 36mm fit horizontally? Blender sensor fit AUTO -> larger dim (height) for portrait
    fpx = lens / 36.0 * H
    sun = np.array([math.sin(math.radians(38))*math.sin(math.radians(52)), -math.cos(math.radians(38))*math.sin(math.radians(52)), math.cos(math.radians(52))])
    sun = -sun / np.linalg.norm(sun) * -1
    polys = []
    for name, geo, loc, rot in K.CAPTURE:
        off = np.array(loc, float)
        if name in last and last[name]:
            fr = max([f for f in last[name] if f <= frame] or [min(last[name])])
            off = np.array(last[name][fr], float)
        V = np.array(geo.v, float)
        if rot != (0, 0, 0):
            rz = math.radians(rot[2]); c, s = math.cos(rz), math.sin(rz)
            V = V @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])
        V = V + off
        for face, mi in zip(geo.f, geo.mi):
            P = V[face]
            n = np.zeros(3)
            for i in range(len(P)):
                a, b = P[i], P[(i+1) % len(P)]
                n += [(a[1]-b[1])*(a[2]+b[2]), (a[2]-b[2])*(a[0]+b[0]), (a[0]-b[0])*(a[1]+b[1])]
            ln = np.linalg.norm(n)
            if ln == 0: continue
            n /= ln
            c = P.mean(0)
            if np.dot(n, eye - c) <= 0: continue
            rel = P - eye
            z = rel @ fwd
            if (z < 0.1).any(): continue
            sx = W/2 + (rel @ right) / z * fpx; sy = H/2 - (rel @ up) / z * fpx
            if sx.max() < 0 or sx.min() > W or sy.max() < 0 or sy.min() > H: continue
            m = geo.slots[mi]
            rgb = np.array(K.PREVIEW_RGB.get(m.name, (200, 0, 200)), float)
            shade = 0.55 + 0.5 * max(0, float(np.dot(n, np.array([0.45, -0.55, 0.7]) / np.linalg.norm([0.45, -0.55, 0.7]))))
            polys.append((z.mean(), list(zip(sx, sy)), tuple(int(v) for v in np.clip(rgb*shade, 0, 255))))
    polys.sort(key=lambda p: -p[0])
    img = Image.new("RGB", (W, H), (170, 205, 240)); d = ImageDraw.Draw(img)
    for _, pts, col in polys: d.polygon(pts, fill=col, outline=col)
    img.save(out); return len(polys)
n_frames = int(round(spec['duration'] * spec.get('fps', 30)))
for fr in (1, n_frames // 4, n_frames - 6):
    n = render(fr, os.path.join(OUT, f"prev_{fr}.png"))
    print("[test] frame", fr, "faces drawn", n)
# overview cameras
cams.clear()
cams[1] = ((-18.0, -40.0, 16.0), (0.0, 10.0, 4.0))
render(1, os.path.join(OUT, "overview.png"), 960, 960, lens=24)
cams[1] = ((6.0, -3.0, 2.0), (-2.0, 9.0, 4.0))
render(1, os.path.join(OUT, "street_eye.png"), 540, 960, lens=24)
