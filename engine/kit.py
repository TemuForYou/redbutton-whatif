"""Blender scene kit v2 (runs INSIDE Blender 4.2 LTS).

Layers (see docs/TEMPLATE-PROMPT-v1.md):
  1 texture   : procedural Cycles materials, cached by (recipe, params)        -> M(...)
  2 shape     : silhouettes built in pure python (engine/geo.py), one mesh per
                building / prop / falling object, several material slots       -> make_object(...)
  3 variation : generators driven by random.Random(seed)                        -> building(), crate(), street(), props()
  4 camera    : camera rig + keyframes (unchanged from v1)                      -> camera(), orbit_key()

Blender API used (kept deliberately small): bpy.data.{objects,meshes,materials,cameras,lights,worlds}.new/remove,
Mesh.from_pydata / update / polygons.foreach_set, material node_tree.nodes.new / links.new, keyframe_insert,
bpy.ops.render.render only (in blender_main). No context-dependent bpy.ops.
"""
import math
import random

import bpy

from engine.geo import Geo

STATS = {"objects": 0, "tris": 0}
_MATS = {}
PREVIEW_RGB = {}          # material name -> representative sRGB (for offline previews/tests)
CAPTURE = None            # set to a list in tests to capture (name, geo, loc) of every built object


# =============================================================== utils
def srgb_to_lin(c):
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def lin(rgb):
    return tuple(srgb_to_lin(v) for v in rgb) + (1.0,)


def jitter(rnd, rgb, amt=10):
    return tuple(max(0, min(255, int(c + rnd.uniform(-amt, amt)))) for c in rgb)


def reset():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for blocks in (bpy.data.meshes, bpy.data.materials, bpy.data.cameras, bpy.data.lights):
        for b in list(blocks):
            blocks.remove(b)
    _MATS.clear()
    PREVIEW_RGB.clear()
    STATS["objects"] = 0
    STATS["tris"] = 0


def link(ob):
    bpy.context.scene.collection.objects.link(ob)
    STATS["objects"] += 1
    return ob


# =============================================================== 1. materials (procedural)
class _NT:
    """tiny node-tree helper: only stable 4.x node types and socket names."""

    def __init__(self, mat):
        self.nt = mat.node_tree
        self.bsdf = self.nt.nodes.get("Principled BSDF")
        self._tc = None

    def new(self, kind, **props):
        n = self.nt.nodes.new(kind)
        for k, v in props.items():
            setattr(n, k, v)
        return n

    def link(self, a, b):
        self.nt.links.new(a, b)

    def _set(self, sock, val):
        if hasattr(val, "is_output") or hasattr(val, "links"):
            self.link(val, sock)
        else:
            sock.default_value = val

    def obj(self):
        if self._tc is None:
            self._tc = self.new("ShaderNodeTexCoord")
        return self._tc.outputs["Object"]

    def wall(self):
        """(x+y, z, 0): a 2D chart that works on axis-aligned vertical faces (bricks, formwork, corrugation)."""
        sep = self.new("ShaderNodeSeparateXYZ")
        self.link(self.obj(), sep.inputs[0])
        s = self.math("ADD", sep.outputs["X"], sep.outputs["Y"])
        comb = self.new("ShaderNodeCombineXYZ")
        self.link(s, comb.inputs["X"])
        self.link(sep.outputs["Z"], comb.inputs["Y"])
        return comb.outputs["Vector"]

    def noise(self, vec, scale, detail=2.0, rough=0.5):
        n = self.new("ShaderNodeTexNoise")
        n.inputs["Scale"].default_value = scale
        n.inputs["Detail"].default_value = min(detail, 4.0)
        n.inputs["Roughness"].default_value = rough
        self.link(vec, n.inputs["Vector"])
        return n.outputs["Fac"]

    def edges(self, vec, scale):
        v = self.new("ShaderNodeTexVoronoi")
        v.feature = "DISTANCE_TO_EDGE"
        v.inputs["Scale"].default_value = scale
        self.link(vec, v.inputs["Vector"])
        return v.outputs["Distance"]

    def wave(self, vec, scale, distortion=0.0, detail=0.0, direction="X"):
        w = self.new("ShaderNodeTexWave")
        w.wave_type = "BANDS"
        w.bands_direction = direction
        w.inputs["Scale"].default_value = scale
        w.inputs["Distortion"].default_value = distortion
        w.inputs["Detail"].default_value = min(detail, 4.0)
        self.link(vec, w.inputs["Vector"])
        return w.outputs["Fac"]

    def brick(self, vec, scale, brick_w, row_h, mortar):
        """returns (mortar_mask 1=mortar, per-brick value 0..1)."""
        b = self.new("ShaderNodeTexBrick")
        b.inputs["Color1"].default_value = (1, 1, 1, 1)
        b.inputs["Color2"].default_value = (0, 0, 0, 1)
        b.inputs["Mortar"].default_value = (0.5, 0.5, 0.5, 1)
        b.inputs["Scale"].default_value = scale
        b.inputs["Mortar Size"].default_value = mortar
        b.inputs["Brick Width"].default_value = brick_w
        b.inputs["Row Height"].default_value = row_h
        self.link(vec, b.inputs["Vector"])
        bw = self.new("ShaderNodeRGBToBW")
        self.link(b.outputs["Color"], bw.inputs["Color"])
        return b.outputs["Fac"], bw.outputs["Val"]

    def math(self, op, a, b=0.0, clamp=False):
        m = self.new("ShaderNodeMath")
        m.operation = op
        m.use_clamp = clamp
        self._set(m.inputs[0], a)
        self._set(m.inputs[1], b)
        return m.outputs[0]

    def ramp(self, fac, stops, constant=False):
        r = self.new("ShaderNodeValToRGB")
        if constant:
            r.color_ramp.interpolation = "CONSTANT"
        els = r.color_ramp.elements
        els[0].position, els[0].color = stops[0][0], lin(stops[0][1])
        els[1].position, els[1].color = stops[-1][0], lin(stops[-1][1])
        for pos, rgb in stops[1:-1]:
            e = els.new(pos)
            e.color = lin(rgb)
        self._set(r.inputs["Fac"], fac)
        return r.outputs["Color"]

    def base(self, color):
        self._set(self.bsdf.inputs["Base Color"], color)

    def rough(self, value):
        self._set(self.bsdf.inputs["Roughness"], value)

    def metal(self, value):
        self.bsdf.inputs["Metallic"].default_value = value

    def bump(self, height, strength=0.2, distance=0.02):
        b = self.new("ShaderNodeBump")
        b.inputs["Strength"].default_value = strength
        b.inputs["Distance"].default_value = distance
        self.link(height, b.inputs["Height"])
        self.link(b.outputs["Normal"], self.bsdf.inputs["Normal"])

    def emit(self, rgb, strength):
        self.bsdf.inputs["Emission Color"].default_value = lin(rgb)
        self.bsdf.inputs["Emission Strength"].default_value = max(0.0, min(2.0, strength))


def _rough_var(t, fac, lo, hi):
    """roughness = lo + fac*(hi-lo)"""
    return t.math("ADD", t.math("MULTIPLY", fac, hi - lo), lo)


def _recipe(kind, p):
    """build one procedural material. p: dict of params (all hashable)."""
    name = kind + "_" + "_".join(f"{v}" for _, v in sorted(p.items()))
    m = bpy.data.materials.new(name[:60])
    m.use_nodes = True
    t = _NT(m)
    rgb = p.get("rgb", (128, 128, 128))
    if kind == "asphalt":
        o = t.obj()
        grain = t.noise(o, 70.0, 2.0, 0.6)
        patch = t.noise(o, 0.5, 2.0, 0.5)
        crack = t.math("LESS_THAN", t.edges(o, 0.25), 0.012)
        tone = t.math("ADD", t.math("MULTIPLY", grain, 0.35), t.math("MULTIPLY", patch, 0.65))
        tone = t.math("MULTIPLY", tone, t.math("SUBTRACT", 1.0, t.math("MULTIPLY", crack, 0.85)))
        t.base(t.ramp(tone, [(0.0, (34, 34, 38)), (0.45, (58, 58, 64)), (1.0, (92, 92, 96))]))
        t.rough(_rough_var(t, patch, 0.78, 0.95))
        t.bump(t.math("SUBTRACT", grain, t.math("MULTIPLY", crack, 0.6)), 0.25)
    elif kind == "paving":            # sidewalk blocks with grout lines
        mortar, var = t.brick(t.obj(), p["scale"], 0.5, 0.5, 0.03)
        dirt = t.noise(t.obj(), 1.2, 3.0, 0.6)
        tile = t.math("MULTIPLY", t.math("ADD", t.math("MULTIPLY", var, 0.5), t.math("MULTIPLY", dirt, 0.5)), 0.74)
        f = t.math("ADD", t.math("MULTIPLY", tile, t.math("SUBTRACT", 1.0, mortar)), mortar, clamp=True)
        c = rgb
        t.base(t.ramp(f, [(0.0, c), (0.37, tuple(min(255, x + 18) for x in c)),
                          (0.74, tuple(min(255, x + 34) for x in c)), (0.75, (96, 94, 90)), (1.0, (84, 82, 78))]))
        t.rough(0.85)
        t.bump(t.math("SUBTRACT", 1.0, mortar), 0.35)
    elif kind == "brick":
        mortar, var = t.brick(t.wall(), 2.0, 0.5, 0.13, 0.025)
        soot = t.noise(t.obj(), 0.8, 3.0, 0.55)
        tone = t.math("MULTIPLY", t.math("ADD", t.math("MULTIPLY", var, 0.6), t.math("MULTIPLY", soot, 0.4)), 0.74)
        f = t.math("ADD", t.math("MULTIPLY", tone, t.math("SUBTRACT", 1.0, mortar)), mortar, clamp=True)
        dark = tuple(int(x * 0.7) for x in rgb)
        t.base(t.ramp(f, [(0.0, dark), (0.37, rgb), (0.74, tuple(min(255, x + 25) for x in rgb)),
                          (0.75, (176, 170, 160)), (1.0, (160, 154, 146))]))
        t.rough(0.9)
        t.bump(t.math("SUBTRACT", 1.0, mortar), 0.45)
    elif kind == "concrete":
        o = t.obj()
        stain = t.noise(o, 1.4, 3.0, 0.55)
        grain = t.noise(o, 40.0, 2.0, 0.5)
        form = t.math("GREATER_THAN", t.wave(t.wall(), 0.9, 0.0, 0.0, "Y"), 0.97)
        tone = t.math("SUBTRACT", t.math("ADD", t.math("MULTIPLY", stain, 0.8), t.math("MULTIPLY", grain, 0.2)),
                      t.math("MULTIPLY", form, 0.25))
        t.base(t.ramp(tone, [(0.0, tuple(int(x * 0.72) for x in rgb)), (0.5, rgb), (1.0, tuple(min(255, x + 18) for x in rgb))]))
        t.rough(_rough_var(t, stain, 0.75, 0.95))
        t.bump(t.math("SUBTRACT", grain, form), 0.12)
    elif kind == "plaster":           # painted facade
        o = t.obj()
        stain = t.noise(o, 0.9, 3.0, 0.5)
        grain = t.noise(o, 55.0, 1.0, 0.5)
        tone = t.math("ADD", t.math("MULTIPLY", stain, 0.85), t.math("MULTIPLY", grain, 0.15))
        t.base(t.ramp(tone, [(0.0, tuple(int(x * 0.82) for x in rgb)), (0.55, rgb), (1.0, tuple(min(255, x + 10) for x in rgb))]))
        t.rough(0.8)
        t.bump(grain, 0.08)
    elif kind == "cardboard":
        flute = t.wave(t.wall(), 38.0, 0.0, 0.0, "X")
        blot = t.noise(t.obj(), 3.0, 3.0, 0.5)
        tone = t.math("ADD", t.math("MULTIPLY", blot, 0.8), t.math("MULTIPLY", flute, 0.2))
        t.base(t.ramp(tone, [(0.0, (140, 100, 62)), (0.5, rgb), (1.0, (204, 166, 118))]))
        t.rough(0.92)
        t.bump(flute, 0.18)
    elif kind == "wood":
        o = t.obj()
        grain = t.wave(o, 2.2, 7.0, 2.0, "X")
        knot = t.noise(o, 5.0, 2.0, 0.6)
        tone = t.math("ADD", t.math("MULTIPLY", grain, 0.7), t.math("MULTIPLY", knot, 0.3))
        t.base(t.ramp(tone, [(0.0, tuple(int(x * 0.62) for x in rgb)), (0.5, rgb), (1.0, tuple(min(255, x + 28) for x in rgb))]))
        t.rough(_rough_var(t, knot, 0.6, 0.85))
        t.bump(grain, 0.2)
    elif kind in ("metal", "corrugated"):
        o = t.obj()
        wear = t.noise(o, 6.0, 3.0, 0.6)
        scr = t.math("GREATER_THAN", t.wave(o, 18.0, 9.0, 1.0, "DIAGONAL"), 0.94)
        tone = t.math("ADD", t.math("MULTIPLY", wear, 0.7), t.math("MULTIPLY", scr, 0.5), clamp=True)
        t.base(t.ramp(tone, [(0.0, tuple(int(x * 0.75) for x in rgb)), (0.6, rgb), (1.0, (205, 205, 210))]))
        t.metal(p.get("metallic", 0.55))
        t.rough(_rough_var(t, wear, 0.3, 0.7))
        if kind == "corrugated":
            t.bump(t.wave(t.wall(), 6.0, 0.0, 0.0, "Y"), 0.6, 0.05)
        else:
            t.bump(scr, 0.15)
    elif kind == "plastic":
        t.base(t.ramp(t.noise(t.obj(), 4.0, 2.0, 0.5), [(0.0, tuple(int(x * 0.9) for x in rgb)), (1.0, rgb)]))
        t.rough(0.35)
    elif kind == "glass":
        refl = t.noise(t.obj(), 0.7, 2.0, 0.5)
        t.base(t.ramp(refl, [(0.0, (16, 22, 34)), (1.0, (58, 74, 96))]))
        t.rough(0.06)
        t.metal(0.3)
        if p.get("lit", 0) > 0:
            t.emit((255, 214, 150), p["lit"])
    elif kind == "paint":            # road markings, slightly worn
        worn = t.math("GREATER_THAN", t.noise(t.obj(), 9.0, 3.0, 0.6), 0.62)
        t.base(t.ramp(worn, [(0.0, rgb), (1.0, (96, 96, 100))], constant=True))
        t.rough(0.7)
    elif kind == "canvas":
        t.base(t.ramp(t.noise(t.obj(), 3.0, 2.0, 0.5), [(0.0, tuple(int(x * 0.8) for x in rgb)), (1.0, rgb)]))
        t.rough(0.9)
    elif kind == "foliage":
        t.base(t.ramp(t.noise(t.obj(), 3.5, 3.0, 0.6), [(0.0, tuple(int(x * 0.6) for x in rgb)), (0.6, rgb),
                                                        (1.0, tuple(min(255, x + 30) for x in rgb))]))
        t.rough(0.85)
    elif kind == "bark":
        t.base(t.ramp(t.wave(t.obj(), 6.0, 4.0, 2.0, "Z"), [(0.0, (60, 42, 30)), (1.0, rgb)]))
        t.rough(0.95)
    elif kind == "grass":
        t.base(t.ramp(t.noise(t.obj(), 0.6, 3.0, 0.5), [(0.0, (86, 128, 70)), (1.0, rgb)]))
        t.rough(0.95)
    elif kind == "lamp":
        t.base(lin(rgb))
        t.emit(rgb, p.get("strength", 0.0))
        t.rough(0.3)
    else:                              # "matte": flat color (creature, signs)
        t.base(lin(rgb))
        t.rough(p.get("rough", 0.6))
    PREVIEW_RGB[m.name] = rgb
    return m


def M(kind, **params):
    """cached material. Randomised colors must be quantised before calling (palette index or jitter step)."""
    key = (kind, tuple(sorted(params.items())))
    if key not in _MATS:
        _MATS[key] = _recipe(kind, params)
    return _MATS[key]


def mat(name, rgb, rough=0.65, emis=None, emis_strength=0.0):
    """v1-compatible flat material."""
    return M("matte", rgb=tuple(rgb), rough=rough)


# =============================================================== 2. objects from Geo
def make_object(name, geo, loc=(0, 0, 0), rot=(0, 0, 0)):
    me = bpy.data.meshes.new(name)
    me.from_pydata(geo.v, [], geo.f)
    me.update(calc_edges=True)
    for m in geo.slots:
        me.materials.append(m)
    n = len(geo.f)
    me.polygons.foreach_set("material_index", list(geo.mi))
    me.polygons.foreach_set("use_smooth", [False] * n)     # flat shading = low-poly look
    me.update()
    ob = bpy.data.objects.new(name, me)
    ob.location = loc
    ob.rotation_euler = tuple(math.radians(a) for a in rot)
    link(ob)
    STATS["tris"] += geo.tris
    if CAPTURE is not None:
        CAPTURE.append((name, geo, tuple(loc), tuple(rot)))
    return ob


def box(name, size, loc=(0, 0, 0), material=None):
    """v1-compatible single box object."""
    g = Geo()
    g.box((0, 0, 0), size, material or M("matte", rgb=(200, 200, 200)))
    return make_object(name, g, loc)


def ico(name, radius, loc=(0, 0, 0), material=None, sub=1):
    g = Geo()
    g.ico((0, 0, 0), radius, material or M("matte", rgb=(200, 200, 200)), sub=sub)
    return make_object(name, g, loc)


def empty(name, loc=(0, 0, 0)):
    e = bpy.data.objects.new(name, None)
    link(e)
    e.location = loc
    return e


# =============================================================== 3. generators (seeded variation)
WALL_STYLES = {
    "brick": [(150, 70, 52), (126, 60, 46), (168, 96, 70)],
    "plaster": [(236, 222, 196), (206, 226, 222), (240, 206, 196), (214, 222, 238), (232, 232, 226)],
    "concrete": [(178, 176, 170), (156, 158, 160), (196, 190, 178)],
}
AWNING = [(206, 54, 48), (40, 110, 170), (40, 140, 90), (226, 160, 40)]
SIGN = [(250, 250, 250), (30, 60, 120), (200, 40, 40), (250, 200, 40)]


def wall_material(rnd):
    style = rnd.choices(["brick", "plaster", "concrete"], weights=[3, 4, 3])[0]
    i = rnd.randrange(len(WALL_STYLES[style]))
    return M(style, rgb=WALL_STYLES[style][i]), style


def _windows(g, rnd, face, x0, x1, z0, floors, fh, cols, ww, wh, wall_y, frame, glass_dark, glass_lit, lit_ratio,
             sill_mat, axis="x"):
    """window grid on one facade. axis 'x': facade along X at y=wall_y (front, faces -Y when face=-1).
    axis 'y': facade along Y at x=wall_y (sides)."""
    span = x1 - x0
    for fl in range(floors):
        zc = z0 + fl * fh + fh * 0.55
        for c in range(cols):
            u = x0 + span * (c + 0.5) / cols
            glass = glass_lit if rnd.random() < lit_ratio else glass_dark
            if axis == "x":
                g.box((u, wall_y + face * 0.04, zc), (ww + 0.16, 0.1, wh + 0.16), frame)
                g.box((u, wall_y + face * 0.07, zc), (ww, 0.06, wh), glass)
                g.box((u, wall_y + face * 0.12, zc - wh / 2 - 0.1), (ww + 0.3, 0.2, 0.08), sill_mat)
            else:
                g.box((wall_y + face * 0.04, u, zc), (0.1, ww + 0.16, wh + 0.16), frame)
                g.box((wall_y + face * 0.07, u, zc), (0.06, ww, wh), glass)
                g.box((wall_y + face * 0.12, u, zc - wh / 2 - 0.1), (0.2, ww + 0.3, 0.08), sill_mat)


def building(rnd, name, x, y, w, d, floors, cfg=None, far=False):
    """one building = one object. Front facade faces -Y (camera side). Origin at front-center ground.
    Returns (object, height)."""
    cfg = cfg or {}
    lit_ratio = cfg.get("window_lit_ratio", 0.15)
    emis = cfg.get("window_emission", 0.6)
    g = Geo()
    wmat, style = wall_material(rnd)
    roofm = M("concrete", rgb=(150, 150, 148))
    frame = M("plastic", rgb=rnd.choice([(236, 236, 232), (60, 62, 68), (120, 90, 60)]))
    gdark = M("glass", lit=0)
    glit = M("glass", lit=round(min(2.0, emis), 2))
    metal = M("metal", rgb=(140, 144, 150), metallic=0.7)
    sill = M("concrete", rgb=(196, 190, 178))
    fh_ground, fh = 3.6, 3.0

    tiers = [(w, d, floors, 0.0)]
    if floors >= 6 and rnd.random() < 0.6 and not far:
        k = rnd.randint(2, 3)
        inset = rnd.uniform(1.0, 1.6)
        tiers = [(w, d, floors - k, 0.0), (w - 2 * inset, d - inset, k, inset)]
    z = 0.0
    for ti, (tw, td, tf, inset) in enumerate(tiers):
        th = (fh_ground + (tf - 1) * fh) if ti == 0 else tf * fh
        yc = inset + td / 2                       # front face at y=inset
        g.box((0, yc, z + th / 2), (tw, td, th), wmat)
        if far:
            # cheap bands instead of individual windows
            for fl in range(tf):
                g.box((0, inset - 0.04, z + fl * fh + fh * 0.55), (tw * 0.86, 0.08, fh * 0.42), gdark)
        else:
            z0 = z + (fh_ground if ti == 0 else 0.0)
            nfl = tf - (1 if ti == 0 else 0)
            cols = max(2, int((tw - 0.8) / 1.9))
            ww, wh = rnd.uniform(0.85, 1.25), rnd.uniform(1.15, 1.55)
            _windows(g, rnd, -1, -tw / 2 + 0.5, tw / 2 - 0.5, z0, nfl, fh, cols, ww, wh, inset, frame, gdark, glit,
                     lit_ratio, sill, "x")
            scols = max(1, int((td - 1.0) / 2.4))
            for side in (-1, 1):
                _windows(g, rnd, side, inset + 0.6, inset + td - 0.6, z0, nfl, fh, scols, ww * 0.9, wh, side * tw / 2,
                         frame, gdark, glit, lit_ratio, sill, "y")
        z += th
        # parapet on every roof edge of this tier
        pt, ph = 0.22, 0.6
        g.box((0, inset + pt / 2, z + ph / 2), (tw, pt, ph), roofm)
        g.box((0, inset + td - pt / 2, z + ph / 2), (tw, pt, ph), roofm)
        g.box((-tw / 2 + pt / 2, yc, z + ph / 2), (pt, td, ph), roofm)
        g.box((tw / 2 - pt / 2, yc, z + ph / 2), (pt, td, ph), roofm)
    top_w, top_d, _, top_in = tiers[-1]
    # rooftop structures
    if not far:
        r = rnd.random()
        cx, cy = rnd.uniform(-top_w / 4, top_w / 4), top_in + top_d * rnd.uniform(0.45, 0.7)
        if r < 0.35:                                   # water tank on legs
            for lx in (-0.5, 0.5):
                for ly in (-0.5, 0.5):
                    g.box((cx + lx, cy + ly, z + 0.5), (0.12, 0.12, 1.0), metal)
            g.cyl((cx, cy, z + 1.0), 0.85, 1.5, M("metal", rgb=(170, 176, 186), metallic=0.5), seg=10)
        elif r < 0.7:                                  # AC units
            for i in range(rnd.randint(2, 4)):
                g.box((cx + (i - 1.5) * 1.1, cy, z + 0.35), (0.9, 0.6, 0.7), M("metal", rgb=(210, 212, 214), metallic=0.3))
        else:                                          # stair house + door
            g.box((cx, cy, z + 1.3), (2.4, 2.4, 2.6), wmat)
            g.box((cx, cy - 1.22, z + 1.0), (0.9, 0.06, 2.0), metal)
        if rnd.random() < 0.5:                         # antenna
            g.box((cx + 1.6, cy + 0.6, z + 1.6), (0.06, 0.06, 3.2), metal)
            g.box((cx + 1.6, cy + 0.6, z + 2.8), (1.2, 0.05, 0.05), metal)
        # ground floor: shutter or shopfront + awning + plain sign (no text)
        if rnd.random() < 0.45:
            g.box((0, -0.05, 1.35), (w * 0.7, 0.1, 2.7), M("corrugated", rgb=(150, 154, 160), metallic=0.8))
        else:
            g.box((0, -0.04, 1.3), (w * 0.72, 0.08, 2.3), gdark)
            g.box((0, -0.06, 1.3), (0.08, 0.12, 2.3), frame)
        aw = M("canvas", rgb=rnd.choice(AWNING))
        g.box((0, -0.55, 3.05), (w * 0.8, 1.2, 0.08), aw, rot=(-18, 0, 0))
        g.box((0, -0.05, 3.35), (w * 0.6, 0.12, 0.45), M("plastic", rgb=rnd.choice(SIGN)))
        # drain pipe
        px = rnd.choice([-1, 1]) * (w / 2 - 0.3)
        g.box((px, -0.08, z / 2), (0.14, 0.14, z), metal)
    ob = make_object(name, g, (x, y, 0))
    return ob, z


def city_block(rnd, x0, x1, y_front, cfg=None, depth=(7, 11), floors=(3, 9), prefix="bld", far=False):
    """fill frontage x0..x1 with buildings of random width/height. Returns list of (obj, x, width, height)."""
    out = []
    x = x0
    i = 0
    while x < x1 - 3:
        w = min(rnd.uniform(5.0, 9.0), x1 - x)
        d = rnd.uniform(*depth)
        fl = rnd.randint(*floors)
        ob, h = building(rnd, f"{prefix}_{i:02d}", x + w / 2, y_front + rnd.uniform(0, 0.6), w - 0.3, d, fl, cfg, far)
        out.append((ob, x + w / 2, w, h))
        x += w
        i += 1
    return out


def street(rnd, cfg=None):
    """asphalt road along X at y_center, lane paint, crosswalk, curbs, sidewalks/plaza. Few big objects."""
    cfg = cfg or {}
    yc, rw = cfg.get("road_y", -5.0), cfg.get("road_width", 7.0)
    y_near, y_far = yc + rw / 2, yc - rw / 2           # near = plaza side (+Y)
    L = 140.0
    side_z = cfg.get("sidewalk_z", 0.15)
    g = Geo()
    g.box((0, 40, -0.06), (400, 300, 0.1), M("grass", rgb=(118, 150, 96)))
    g.box((0, yc, -0.1), (L, rw, 0.2), M("asphalt"))
    paving = M("paving", rgb=(170, 166, 158), scale=1.25)
    g.box((0, (y_near + 7.6) / 2, side_z / 2 - 0.05), (L, 7.6 - y_near, side_z + 0.1), paving)
    g.box((0, (y_far - 4.0 + y_far) / 2, side_z / 2 - 0.05), (L, 4.0, side_z + 0.1), paving)
    curb = M("concrete", rgb=(196, 194, 188))
    for yy in (y_near + 0.15, y_far - 0.15):
        g.box((0, yy, side_z / 2 + 0.005), (L, 0.3, side_z + 0.03), curb)
    ground = make_object("ground", g)
    # markings
    pm = Geo()
    white = M("paint", rgb=(236, 236, 232))
    yellow = M("paint", rgb=(240, 190, 40))
    cw0, cw1 = cfg.get("crosswalk_x", (-2.2, 2.2))
    x = -L / 2
    while x < L / 2:
        if not (cw0 - 1.0 < x < cw1 + 1.0):
            pm.box((x + 1.5, yc - 0.12, 0.004), (3.0, 0.14, 0.012), yellow)
            pm.box((x + 1.5, yc + 0.12, 0.004), (3.0, 0.14, 0.012), yellow)
        x += 3.0
    for yy in (y_near - 0.35, y_far + 0.35):
        pm.box((0, yy, 0.004), (L, 0.15, 0.012), white)
    n = int(rw / 0.9)
    for k in range(n):
        yy = y_far + 0.6 + k * (rw - 1.2) / max(1, n - 1)
        pm.box(((cw0 + cw1) / 2, yy, 0.005), (cw1 - cw0, 0.45, 0.012), white)
    for xx in (cw0 - 0.5, cw1 + 0.5):                      # stop lines
        pm.box((xx, yc + (rw / 4 if xx < 0 else -rw / 4), 0.005), (0.3, rw / 2 - 0.4, 0.012), white)
    make_object("markings", pm)
    return {"y_near": y_near, "y_far": y_far, "side_z": side_z}


def street_lamp(rnd, name, x, y, z=0.15, strength=0.0):
    g = Geo()
    pole = M("metal", rgb=(64, 70, 78), metallic=0.6)
    g.cyl((0, 0, 0), 0.12, 0.3, pole, seg=8)
    g.cyl((0, 0, 0.3), 0.07, 5.2, pole, seg=8)
    g.box((0, -0.55, 5.4), (0.08, 1.2, 0.08), pole)
    g.cbox((0, -1.1, 5.32), (0.36, 0.6, 0.16), 0.04, pole)
    g.box((0, -1.1, 5.22), (0.28, 0.5, 0.04), M("lamp", rgb=(255, 236, 200), strength=round(strength, 2)))
    return make_object(name, g, (x, y, z))


def bollard(rnd, name, x, y, z=0.15):
    g = Geo()
    g.cyl((0, 0, 0), 0.11, 0.85, M("metal", rgb=(70, 74, 80), metallic=0.5), seg=8)
    g.cyl((0, 0, 0.62), 0.115, 0.1, M("paint", rgb=(240, 190, 40)), seg=8)
    return make_object(name, g, (x, y, z))


TREE_GREENS = [(76, 140, 66), (98, 156, 70), (60, 120, 70)]


def tree(rnd, name, x, y, z=0.15):
    g = Geo()
    h = rnd.uniform(1.6, 2.4)
    g.cyl((0, 0, 0), 0.16, h, M("bark", rgb=(110, 80, 56)), seg=7)
    leaf = M("foliage", rgb=rnd.choice(TREE_GREENS))
    for i in range(rnd.randint(2, 3)):
        r = rnd.uniform(0.9, 1.4)
        g.ico((rnd.uniform(-0.35, 0.35), rnd.uniform(-0.35, 0.35), h + r * 0.6 + i * 0.5), r, leaf, sub=1,
              scale=(1, 1, rnd.uniform(0.8, 1.05)), rot=(0, 0, rnd.uniform(0, 60)))
    g.box((0, 0, 0.03), (1.2, 1.2, 0.06), M("metal", rgb=(60, 60, 64), metallic=0.4))   # tree grate
    return make_object(name, g, (x, y, z))


def utility_poles(rnd, name, xs, y, z=0.15, height=8.0):
    """row of concrete poles with cross arms and two wires (one object)."""
    g = Geo()
    con = M("concrete", rgb=(170, 168, 162))
    met = M("metal", rgb=(50, 52, 56), metallic=0.5)
    for x in xs:
        g.cyl((x, 0, 0), 0.16, height, con, seg=8, r_top=0.12)
        g.box((x, 0, height - 0.6), (0.12, 1.8, 0.12), met)
        for dy in (-0.7, 0, 0.7):
            g.cyl((x, dy, height - 0.54), 0.05, 0.14, M("plastic", rgb=(220, 220, 214)), seg=6)
    for dy in (-0.7, 0.7):
        g.box(((xs[0] + xs[-1]) / 2, dy, height - 0.42), (xs[-1] - xs[0], 0.025, 0.025), met)
    return make_object(name, g, (0, y, z))


def bench(rnd, name, x, y, z=0.15, rz=0.0):
    g = Geo()
    wood = M("wood", rgb=(168, 120, 74))
    met = M("metal", rgb=(60, 62, 66), metallic=0.6)
    for i in range(3):
        g.box((0, -0.18 + i * 0.18, 0.45), (1.6, 0.14, 0.05), wood)
    g.box((0, 0.26, 0.75), (1.6, 0.05, 0.3), wood)
    for sx in (-0.65, 0.65):
        g.box((sx, 0.0, 0.22), (0.06, 0.5, 0.44), met)
    return make_object(name, g, (x, y, z), (0, 0, rz))


def planter(rnd, name, x, y, z=0.15):
    g = Geo()
    g.box((0, 0, 0.3), (1.4, 0.7, 0.6), M("concrete", rgb=(186, 182, 172)))
    leaf = M("foliage", rgb=rnd.choice(TREE_GREENS))
    for i in range(3):
        g.ico((-0.4 + i * 0.4, 0, 0.75), 0.32, leaf, sub=1, scale=(1, 0.9, 0.8))
    return make_object(name, g, (x, y, z))


def props(rnd, area, keep_out, cfg=None):
    """scatter props on the plaza/sidewalk. area=(x0,x1,y0,y1); keep_out=list of (x0,x1,y0,y1)."""
    cfg = cfg or {}
    z = cfg.get("sidewalk_z", 0.15)
    x0, x1, y0, y1 = area

    def free(x, y, pad=0.8):
        return all(not (a - pad < x < b + pad and c - pad < y < d + pad) for a, b, c, d in keep_out)

    made = []
    # lamps + bollards along the curb (regular, with jitter)
    x = x0 + 2
    i = 0
    while x < x1 - 2:
        if free(x, y0 + 0.6):
            if i % 3 == 0:
                made.append(street_lamp(rnd, f"lamp_{i}", x, y0 + 0.6, z, cfg.get("lamp_emission", 0.0)))
            else:
                made.append(bollard(rnd, f"bollard_{i}", x, y0 + 0.5, z))
        x += rnd.uniform(3.0, 4.5)
        i += 1
    # trees, benches, planters at random free spots
    kinds = [(tree, 6), (bench, 3), (planter, 3)]
    for fn, n in kinds:
        tries = 0
        k = 0
        while k < n and tries < 60:
            tries += 1
            px, py = rnd.uniform(x0, x1), rnd.uniform(y0 + 1.5, y1 - 0.8)
            if not free(px, py, 1.5):
                continue
            keep_out.append((px - 1, px + 1, py - 1, py + 1))
            if fn is bench:
                made.append(bench(rnd, f"bench_{k}", px, py, z, rz=rnd.choice([0, 180])))
            else:
                made.append(fn(rnd, f"{fn.__name__}_{k}", px, py, z))
            k += 1
    return made


# ---------------------------------------------------------------- falling objects
CRATE_KINDS = ("crate", "long_crate", "flat_box", "parcel", "drum")
DRUM_COLORS = [(40, 90, 170), (190, 50, 40), (60, 130, 80), (220, 170, 40)]


def crate(rnd, name, kind):
    """build one falling object centred at its own origin. Returns (object, half_height)."""
    g = Geo()
    if kind in ("crate", "long_crate"):
        L = rnd.uniform(1.7, 2.1) if kind == "long_crate" else rnd.uniform(0.95, 1.1)
        W = rnd.uniform(0.85, 1.0)
        Hh = rnd.uniform(0.85, 1.0) if kind == "crate" else rnd.uniform(0.75, 0.9)
        plank = M("wood", rgb=rnd.choice([(196, 150, 96), (178, 132, 84)]))
        frame = M("wood", rgb=(138, 98, 60))
        g.cbox((0, 0, 0), (L, W, Hh), 0.04, plank)
        t = 0.09
        for sx in (-1, 1):                                    # corner posts
            for sy in (-1, 1):
                g.box((sx * (L / 2 - t / 2 + 0.01), sy * (W / 2 - t / 2 + 0.01), 0), (t, t, Hh + 0.02), frame)
        for sz in (-1, 1):                                    # rim bands
            g.box((0, -(W / 2 + 0.01), sz * (Hh / 2 - t / 2)), (L, 0.04, t), frame)
            g.box((0, W / 2 + 0.01, sz * (Hh / 2 - t / 2)), (L, 0.04, t), frame)
            g.box((-(L / 2 + 0.01), 0, sz * (Hh / 2 - t / 2)), (0.04, W, t), frame)
            g.box((L / 2 + 0.01, 0, sz * (Hh / 2 - t / 2)), (0.04, W, t), frame)
        diag = math.degrees(math.atan2(Hh - 2 * t, L - 2 * t))
        dl = math.hypot(L - 2 * t, Hh - 2 * t)
        for sy in (-1, 1):                                    # cross braces on the long faces
            g.box((0, sy * (W / 2 + 0.02), 0), (dl, 0.035, t * 0.9), frame, rot=(0, -diag, 0))
            if kind == "crate":
                g.box((0, sy * (W / 2 + 0.02), 0), (dl, 0.035, t * 0.9), frame, rot=(0, diag, 0))
        half = Hh / 2
    elif kind in ("flat_box", "parcel"):
        L = rnd.uniform(0.9, 1.2) if kind == "flat_box" else rnd.uniform(0.6, 0.85)
        W = rnd.uniform(0.6, 0.9) if kind == "flat_box" else rnd.uniform(0.5, 0.7)
        Hh = rnd.uniform(0.28, 0.4) if kind == "flat_box" else rnd.uniform(0.45, 0.65)
        card = M("cardboard", rgb=rnd.choice([(182, 140, 92), (170, 128, 82)]))
        tape = M("plastic", rgb=rnd.choice([(214, 190, 140), (226, 226, 220), (210, 70, 50)]))
        g.cbox((0, 0, 0), (L, W, Hh), 0.015, card)
        g.box((0, 0, Hh / 2 + 0.003), (L + 0.004, 0.07, 0.008), tape)            # top seam tape
        g.box((L / 2 + 0.003, 0, Hh / 4), (0.008, 0.07, Hh / 2), tape)
        g.box((-L / 2 - 0.003, 0, Hh / 4), (0.008, 0.07, Hh / 2), tape)
        g.box((0, 0, Hh / 2 + 0.006), (0.004, W, 0.006), M("cardboard", rgb=(140, 104, 66)))  # flap line
        if kind == "parcel":                                                       # blank label (no text)
            g.box((L * 0.18, -W / 2 - 0.004, 0), (L * 0.36, 0.008, Hh * 0.4), M("matte", rgb=(246, 246, 242), rough=0.5))
        half = Hh / 2
    else:                                                                          # drum
        r, Hh = rnd.uniform(0.28, 0.32), rnd.uniform(0.85, 0.95)
        body = M("metal", rgb=rnd.choice(DRUM_COLORS), metallic=0.45)
        rim = M("metal", rgb=(120, 124, 130), metallic=0.8)
        g.cyl((0, 0, -Hh / 2), r, Hh, body, seg=12)
        for zz in (-Hh / 2 + 0.03, -Hh / 6, Hh / 6, Hh / 2 - 0.03):
            g.cyl((0, 0, zz - 0.02), r + 0.012, 0.04, rim, seg=12)
        g.cyl((r * 0.5, 0, Hh / 2), 0.04, 0.02, rim, seg=6)                         # bung
        half = Hh / 2
    ob = make_object(name, g, (0, 0, 0))
    return ob, half


# ---------------------------------------------------------------- series character
def creature(name, height, loc, body_rgb=(30, 30, 36)):
    """빨간 버튼 시리즈 공용 물음표 생명체 (v1과 같은 모양, 한 객체). Returns the object (move/scale it)."""
    h = height
    g = Geo()
    body = M("matte", rgb=body_rgb, rough=0.55)
    g.ico((0, 0, 0.56 * h), 0.42 * h, body, sub=1)
    leg = M("matte", rgb=(24, 24, 28), rough=0.6)
    g.box((-0.16 * h, 0, 0.1 * h), (0.13 * h, 0.13 * h, 0.2 * h), leg)
    g.box((0.16 * h, 0, 0.1 * h), (0.13 * h, 0.13 * h, 0.2 * h), leg)
    for sx in (-1, 1):
        g.box((sx * 0.42 * h, -0.03 * h, 0.5 * h), (0.1 * h, 0.1 * h, 0.22 * h), leg)
    g.cbox((0, 0, 1.12 * h), (0.22 * h, 0.12 * h, 0.22 * h), 0.015 * h, M("matte", rgb=(242, 242, 236), rough=0.4))
    return make_object(name, g, loc)


# =============================================================== 4. camera, light, keys (v1 unchanged)
def camera(name="cam", lens=28.0, target=(0, 0, 1)):
    cd = bpy.data.cameras.new(name)
    cd.lens = lens
    cd.clip_start = 0.05
    cd.clip_end = 2000
    co = bpy.data.objects.new(name, cd)
    link(co)
    tgt = empty(name + "_target", target)
    c = co.constraints.new("TRACK_TO")
    c.target = tgt
    c.track_axis = "TRACK_NEGATIVE_Z"
    c.up_axis = "UP_Y"
    bpy.context.scene.camera = co
    return co, tgt


def orbit_key(cam, tgt, frame, azimuth_deg, elev_deg, dist, target=None):
    if target is not None:
        tgt.location = target
        tgt.keyframe_insert("location", frame=frame)
    a, e = math.radians(azimuth_deg), math.radians(elev_deg)
    tx, ty, tz = tgt.location
    cam.location = (tx + dist * math.cos(e) * math.sin(a), ty - dist * math.cos(e) * math.cos(a), tz + dist * math.sin(e))
    cam.keyframe_insert("location", frame=frame)


def sun(energy=3.5, angle_deg=6.0, rot_deg=(50, 0, 35), color=(255, 244, 228)):
    ld = bpy.data.lights.new("sun", "SUN")
    ld.energy = energy
    ld.angle = math.radians(angle_deg)
    ld.color = lin(color)[:3]
    lo = bpy.data.objects.new("sun", ld)
    link(lo)
    lo.rotation_euler = tuple(math.radians(r) for r in rot_deg)
    return lo


def point(name, loc, energy=200, color=(255, 200, 140), radius=0.2):
    ld = bpy.data.lights.new(name, "POINT")
    ld.energy = energy
    ld.color = lin(color)[:3]
    ld.shadow_soft_size = radius
    lo = bpy.data.objects.new(name, ld)
    link(lo)
    lo.location = loc
    return lo


def world(rgb=(170, 205, 240), strength=0.9):
    w = bpy.context.scene.world or bpy.data.worlds.new("world")
    bpy.context.scene.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes.get("Background")
    bg.inputs[0].default_value = lin(rgb)
    bg.inputs[1].default_value = strength


def key_loc(ob, frame, loc):
    ob.location = loc
    ob.keyframe_insert("location", frame=frame)


def key_scale(ob, frame, s):
    ob.scale = (s, s, s) if isinstance(s, (int, float)) else s
    ob.keyframe_insert("scale", frame=frame)


def key_rot(ob, frame, rot_deg):
    ob.rotation_euler = tuple(math.radians(r) for r in rot_deg)
    ob.keyframe_insert("rotation_euler", frame=frame)


def render_settings(w, h, fps, start, end, out_dir, samples=24, bounces=4, look="Medium High Contrast"):
    s = bpy.context.scene
    s.render.engine = "CYCLES"
    s.cycles.device = "CPU"
    s.cycles.samples = samples
    s.cycles.use_adaptive_sampling = True
    s.cycles.adaptive_threshold = 0.02
    s.cycles.use_denoising = True
    try:
        s.cycles.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    s.cycles.max_bounces = bounces
    s.cycles.diffuse_bounces = min(3, bounces)
    s.cycles.glossy_bounces = 2
    s.cycles.transmission_bounces = 2
    s.cycles.volume_bounces = 0
    s.cycles.caustics_reflective = False
    s.cycles.caustics_refractive = False
    s.render.use_persistent_data = True
    s.render.threads_mode = "AUTO"
    s.render.resolution_x = w
    s.render.resolution_y = h
    s.render.resolution_percentage = 100
    s.render.fps = fps
    s.frame_start = start
    s.frame_end = end
    s.render.film_transparent = False
    s.view_settings.view_transform = "AgX"
    for cand in ("AgX - " + look, look):
        try:
            s.view_settings.look = cand
            break
        except Exception:
            continue
    s.render.image_settings.file_format = "PNG"
    s.render.image_settings.color_mode = "RGB"
    s.render.image_settings.color_depth = "8"
    s.render.filepath = out_dir.rstrip("/") + "/f_"
    s.render.use_file_extension = True


def stats_line():
    return f"objects={len(bpy.data.objects)} tris={STATS['tris']} mats={len(bpy.data.materials)}"
