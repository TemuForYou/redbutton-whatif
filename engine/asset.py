"""External CC0 GLB city assets (Kayquer kit-cidade-lowpoly) for the A형 PERSP preset.

Master §4-1/§4-3 (PERSP): image textures 0 is kept because the kit is flat-colour and UV-less; external
CC0 GLBs are allowed and recorded in assets/LICENSES.md. Each model carries 13-15 materials (one per
colour), so 20-40 buildings would blow the ep json `materials: 120` limit. Everything imported here is
therefore remapped onto the cut's own 12-colour palette and shared, which is what `remap_palette` means:
  load_glb()  -> import, bake the axis transform into the mesh, normalise (base z=0, height in metres),
                 replace every material with a cached palette material
  place()     -> link another object to the SAME mesh (one mesh per model, N placements)

Every step is guarded: a model that fails to import is skipped with a [rb] warning, so a cut still
renders with whatever imported.
"""
import hashlib
import json
import math
import os

import bpy
from mathutils import Matrix

from engine import kit as K

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CITY_DIR = os.path.join(ROOT, "assets", "city")

_CACHE = {}


def reset_cache():
    _CACHE.clear()


PALETTE_NAMES = ("light", "brick", "green", "teal", "shadow", "concrete", "asphalt", "wood",
                 "sage", "moss", "olive", "accent")


# ---------------------------------------------------------------- colour
def _to_srgb(c):
    """linear 0..1 (glTF baseColorFactor) -> 0..255 sRGB handled by K.PREVIEW_RGB/PAL values."""
    out = []
    for v in c[:3]:
        v = max(0.0, min(1.0, float(v)))
        s = 12.92 * v if v <= 0.0031308 else 1.055 * (v ** (1 / 2.4)) - 0.055
        out.append(int(round(255 * s)))
    return tuple(out)


def _base_rgb(mat):
    """base colour of an imported glTF material (linear) -> sRGB 0..255."""
    try:
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        if bsdf is not None:
            return _to_srgb(bsdf.inputs["Base Color"].default_value)
    except Exception:
        pass
    try:
        return _to_srgb(mat.diffuse_color)
    except Exception:
        return (150, 150, 150)


def palette():
    return [(n, tuple(K.PAL.get(n, (140, 140, 140)))) for n in PALETTE_NAMES]


def nearest(rgb):
    """nearest palette slot (muted by construction: the GLB colours are flattened onto the cut palette)."""
    best, bd = None, 1e9
    for name, col in palette():
        d = sum((rgb[i] - col[i]) ** 2 for i in range(3))
        if d < bd:
            best, bd = (name, col), d
    return best


def remap_palette(me, log_name=""):
    """replace every material slot of `me` with a cached palette material. Returns how many slots changed."""
    old = [m for m in me.materials if m is not None]
    if not old:
        return 0
    mapping, used = [], []
    for m in old:
        col = nearest(_base_rgb(m))[1]
        if col not in used:
            used.append(col)
        mapping.append(used.index(col))
    me.materials.clear()
    for col in used:
        me.materials.append(K.M("matte", rgb=tuple(col), rough=0.72))
    for p in me.polygons:
        if p.material_index < len(mapping):
            p.material_index = mapping[p.material_index]
    for m in old:                                  # drop the imported datablocks (12-colour rule)
        try:
            if m.users == 0:
                bpy.data.materials.remove(m)
        except Exception:
            pass
    if log_name:
        K.LOG.append(f"[rb] asset {log_name}: {len(old)} materials -> {len(used)} palette slots")
    return len(used)


# ---------------------------------------------------------------- geometry
def _normalise(me, height=None, footprint=None):
    """base centre at the origin, base at z=0, scaled so the height (or the footprint width) matches."""
    co = [v.co for v in me.vertices]
    if not co:
        return 0.0
    xs = [c.x for c in co]
    ys = [c.y for c in co]
    zs = [c.z for c in co]
    dx, dy, dz = max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)
    s = 1.0
    if height and dz > 1e-6:
        s = height / dz
    elif footprint and max(dx, dy) > 1e-6:
        s = footprint / max(dx, dy)
    cx, cy, z0 = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2, min(zs)
    me.transform(Matrix.Diagonal((s, s, s, 1.0)) @ Matrix.Translation((-cx, -cy, -z0)))
    return dz * s


def load_glb(rel, height=None, footprint=None, name=None):
    """import assets/city/<rel>, normalise and palette-remap it. Returns dict(mesh, tris, h, w, d) or None."""
    key = (rel, height, footprint)
    if key in _CACHE:
        return _CACHE[key]
    path = os.path.join(CITY_DIR, rel)
    if not os.path.exists(path):
        K.LOG.append(f"[rb] WARNING asset missing: {rel}")
        return None
    before = {o.name for o in bpy.data.objects}
    try:
        bpy.ops.import_scene.gltf(filepath=path)
    except Exception as e:
        K.LOG.append(f"[rb] WARNING glTF import failed {rel}: {type(e).__name__}: {e}")
        return None
    new = [o for o in bpy.data.objects if o.name not in before]
    meshes = [o for o in new if o.type == "MESH"]
    if not meshes:
        K.LOG.append(f"[rb] WARNING glTF imported no mesh: {rel}")
        for o in new:
            bpy.data.objects.remove(o, do_unlink=True)
        return None
    src = max(meshes, key=lambda o: len(o.data.vertices))
    me = src.data.copy()                           # keep our own copy, then delete the import
    me.name = "asset_" + os.path.basename(rel).replace(".glb", "")
    me.transform(src.matrix_world)                 # bake glTF Y-up -> Blender Z-up into the mesh
    for o in new:
        data = o.data
        nm = o.name
        bpy.data.objects.remove(o, do_unlink=True)
        try:
            if data is not None and data.users == 0 and data is not me:
                bpy.data.meshes.remove(data)
        except Exception:
            pass
        if K.CAPTURE is not None:
            K.CAPTURE[:] = [c for c in K.CAPTURE if c[0] != nm]
    remap_palette(me, log_name=rel)
    h = _normalise(me, height=height, footprint=footprint)
    co = [v.co for v in me.vertices]
    xs, ys = [c.x for c in co], [c.y for c in co]
    tris = sum(len(p.vertices) - 2 for p in me.polygons)
    me.update()
    _CACHE[key] = {"mesh": me, "tris": tris, "h": h,
            "w": max(xs) - min(xs), "d": max(ys) - min(ys), "path": rel}
    return _CACHE[key]


def place(asset, name, x, y, z=0.0, rot_deg=0.0, scale=1.0):
    """link one more object to the asset's mesh (shared mesh, shared materials)."""
    if asset is None:
        return None
    o = bpy.data.objects.new(name, asset["mesh"])
    o.location = (x, y, z)
    o.rotation_euler = (0.0, 0.0, math.radians(rot_deg))
    o.scale = (scale, scale, scale)
    K.link(o)
    K.STATS["tris"] += int(asset["tris"] * scale * scale)
    if K.CAPTURE is not None:                      # offline preview needs the placement, not a Geo
        K.CAPTURE.append((name, None, (x, y, z), (0.0, 0.0, rot_deg)))
    return o


def sha256(rel):
    p = os.path.join(CITY_DIR, rel)
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def manifest():
    p = os.path.join(CITY_DIR, "manifest.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}
