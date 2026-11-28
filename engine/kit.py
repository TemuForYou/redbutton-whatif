"""Blender scene kit v3 (runs INSIDE Blender 4.2 LTS). Master spec: 릴스 마스터 지시문 최종 v2.

Layers (master §4):
  1 texture   : procedural Cycles materials, cached by (recipe, params)               -> M(...)
  2 shape     : silhouettes in pure python (engine/geo.py), one mesh per building/prop  -> make_object(...)
  3 variation : generators driven by random.Random(seed*1000+k)                        -> building(), crate(), crowd()
  4 camera    : ORTHO35 / PERSP24 presets, ortho_scale framing solved from the set      -> camera(), frame_ortho()
  5 motion    : accelerated falls, stretch/squash, bounce, contact shadow               -> animate_fall()

Blender API used (kept small): bpy.data.{objects,meshes,materials,cameras,lights,worlds}.new/remove,
Mesh.from_pydata / update / polygons.foreach_set, node_tree.nodes.new / links.new, keyframe_insert,
Object.color / Object.visible_* (guarded), bpy.ops.render.render only in blender_main. No context-dependent bpy.ops.
"""
import math
import random

import bpy

from engine.geo import Geo, View, fit_ortho, box_extent

STATS = {"objects": 0, "tris": 0}
_MATS = {}
PREVIEW_RGB = {}          # material name -> representative sRGB (offline previews, palette report)
CAPTURE = None            # tests: list of (name, geo, loc, rot)
LOG = []                  # lines printed by blender_main after build
LAYOUT = {"blocks": {}}   # footprints of generated rows (for framing), filled by city_block()
VIEW = None               # geo.View of the main camera once frame_ortho() ran
ANIM = {}                 # tests: object name -> {frame: (loc, rot, scale)} recorded by key_* helpers


# =============================================================== utils
def srgb_to_lin(c):
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def lin(rgb):
    return tuple(srgb_to_lin(v) for v in rgb) + (1.0,)


def hexrgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def shade(rgb, k):
    """value variant: k=0.94 is -6 %."""
    return tuple(max(0, min(255, int(round(c * k)))) for c in rgb)


def mix(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def jitter(rnd, rgb, amt=10):
    return tuple(max(0, min(255, int(c + rnd.uniform(-amt, amt)))) for c in rgb)


def kelvin(k):
    """approximate sRGB of a black body (Tanner Helland fit), good enough for light tint."""
    t = k / 100.0
    r = 255 if t <= 66 else 329.7 * (t - 60) ** -0.1332
    g = 99.47 * math.log(t) - 161.12 if t <= 66 else 288.12 * (t - 60) ** -0.0755
    b = 255 if t >= 66 else (0 if t <= 19 else 138.52 * math.log(t - 10) - 305.04)
    return tuple(int(max(0, min(255, v))) for v in (r, g, b))


def reset():
    global VIEW
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for blocks in (bpy.data.meshes, bpy.data.materials, bpy.data.cameras, bpy.data.lights):
        for b in list(blocks):
            blocks.remove(b)
    _MATS.clear()
    PREVIEW_RGB.clear()
    LOG.clear()
    ANIM.clear()
    LAYOUT["blocks"] = {}
    VIEW = None
    STATS["objects"] = 0
    STATS["tris"] = 0
    set_look({})


def link(ob):
    bpy.context.scene.collection.objects.link(ob)
    STATS["objects"] += 1
    return ob


def ray_only_camera(ob):
    """object seen by the camera only (sky backdrop): no shadow, no light bounce. Guarded: Object.visible_* (3.0+)."""
    for attr in ("visible_shadow", "visible_diffuse", "visible_glossy", "visible_transmission"):
        try:
            setattr(ob, attr, False)
        except Exception:
            pass


def no_shadow(ob):
    try:
        ob.visible_shadow = False
    except Exception:
        pass


# =============================================================== look: palettes (master §7)
PALETTES = {
    # role order: light, brick, green, teal, shadow, accent   (§7-1 [제안] 한국형 낮)
    "KR_DAY_01": ["#EDE4CD", "#BD6B51", "#587A67", "#9FC8CB", "#6B5051", "#E1B86E"],
}
VEG_DEFAULT = ["#7A8459", "#93A08A", "#5A6A4E"]          # olive / sage / moss (§7-3)
TIME_PRESETS = {                                          # §7-4 (day implemented; others keep the same keys)
    "day": {"kelvin": 5600, "sun": 4.2, "world": 0.75, "alt": 52, "fog_max": 0.10, "lit": 0.15,
            "sky": ["#8FB4C9", "#B9D0D8", "#E6E2D2"]},   # top, mid, horizon (옅은 청색·크림)
}

LOOK = {}
PAL = {}
WALL_STYLES, AWNING, ACCENT_RGB, SIGN, TREE_GREENS, DRUM_COLORS, CROWD_COLORS, FAR_WALLS, TRIM = ({},) + ([],) * 8


def set_look(look):
    """build every palette list from look.palette_hex (+accent, vegetation). Re-binds the module lists
    (WALL_STYLES, AWNING, SIGN, TREE_GREENS, DRUM_COLORS ...) so generators only ever pick from them."""
    global LOOK, PAL, WALL_STYLES, AWNING, ACCENT_RGB, SIGN, TREE_GREENS, DRUM_COLORS, CROWD_COLORS, FAR_WALLS, TRIM
    LOOK = dict(look or {})
    tod = TIME_PRESETS.get(LOOK.get("time_of_day", "day"), TIME_PRESETS["day"])
    LOOK.setdefault("time_of_day", "day")
    for k, v in tod.items():
        LOOK.setdefault("_" + k, v)
    hexes = LOOK.get("palette_hex") or PALETTES.get(LOOK.get("palette", "KR_DAY_01"), PALETTES["KR_DAY_01"])
    light, brick, green, teal, shadow, accent = (hexrgb(h) for h in hexes[:6])
    if LOOK.get("accent_hex"):
        accent = hexrgb(LOOK["accent_hex"])
    veg = [hexrgb(h) for h in (LOOK.get("vegetation") or VEG_DEFAULT)]
    # the whole scene uses these 12 colours and nothing else (§7-1: <= 12 incl. accent). Fixed exceptions:
    # window glass (3 types, §6-4), the series creature (black / white), emissive lamps, the sky gradient.
    PAL = {"light": light, "brick": brick, "green": green, "teal": teal, "shadow": shadow, "accent": accent,
           "olive": veg[0], "sage": veg[1], "moss": veg[2],
           "concrete": mix(light, shadow, 0.30), "asphalt": (70, 70, 76), "wood": mix(shadow, accent, 0.5)}
    for k in ("concrete", "asphalt", "wood"):
        if LOOK.get(k + "_hex"):
            PAL[k] = hexrgb(LOOK[k + "_hex"])
    WALL_STYLES = {"plaster": [light, teal], "brick": [brick], "concrete": [PAL["concrete"]]}
    AWNING = [PAL["concrete"], light]                                 # neutral grey / beige (§7-2)
    ACCENT_RGB = accent
    SIGN = [light, teal, shadow]
    TREE_GREENS = veg
    DRUM_COLORS = [green, shadow, teal]
    CROWD_COLORS = [shadow, green, PAL["concrete"]][:max(2, min(3, int(LOOK.get("crowd_colors", 3))))]
    FAR_WALLS = [teal]                     # background silhouettes: one cool tone, reads as distance
    TRIM = [light, shadow, brick]


set_look({})


def palette_report():
    """distinct base colours actually used by non-emissive materials (for the 12-colour rule, §7-1)."""
    used = sorted({rgb for name, rgb in PREVIEW_RGB.items() if not name.startswith(("_sky", "lamp", "_shadow"))})
    return len(used), used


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
        """(x+y, z, 0): a 2D chart for axis-aligned vertical faces (bricks, formwork, corrugation)."""
        sep = self.new("ShaderNodeSeparateXYZ")
        self.link(self.obj(), sep.inputs[0])
        s = self.math("ADD", sep.outputs["X"], sep.outputs["Y"])
        comb = self.new("ShaderNodeCombineXYZ")
        self.link(s, comb.inputs["X"])
        self.link(sep.outputs["Z"], comb.inputs["Y"])
        return comb.outputs["Vector"]

    def axis(self, name):
        sep = self.new("ShaderNodeSeparateXYZ")
        self.link(self.obj(), sep.inputs[0])
        return sep.outputs[name]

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
        """BANDS only; direction X / Y / Z (DIAGONAL removed in v3)."""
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

    def bump(self, height, strength=0.03, distance=0.01):
        b = self.new("ShaderNodeBump")
        b.inputs["Strength"].default_value = strength
        b.inputs["Distance"].default_value = distance
        self.link(height, b.inputs["Height"])
        self.link(b.outputs["Normal"], self.bsdf.inputs["Normal"])

    def emit(self, rgb, strength, color_socket=None):
        if color_socket is not None:
            self.link(color_socket, self.bsdf.inputs["Emission Color"])
        else:
            self.bsdf.inputs["Emission Color"].default_value = lin(rgb)
        self.bsdf.inputs["Emission Strength"].default_value = max(0.0, min(2.0, strength))


def _rough_var(t, fac, lo, hi):
    """roughness = lo + fac*(hi-lo)"""
    return t.math("ADD", t.math("MULTIPLY", fac, hi - lo), lo)


def _recipe(kind, p):
    """one procedural material. p: dict of params (hashable). Roughness/bump ranges follow master §6-2;
    details that end up under 8 px on a 1080x1920 frame are not built (§6-1)."""
    name = kind + "_" + "_".join(f"{v}" for _, v in sorted(p.items()))
    m = bpy.data.materials.new(name[:60])
    m.use_nodes = True
    t = _NT(m)
    rgb = p.get("rgb", (128, 128, 128))
    if kind == "asphalt":                       # big patches + coarse cracks only (no micro gravel)
        o = t.obj()
        patch = t.noise(o, 0.35, 2.0, 0.5)
        crack = t.math("LESS_THAN", t.edges(o, 0.12), 0.02)
        tone = t.math("MULTIPLY", patch, t.math("SUBTRACT", 1.0, t.math("MULTIPLY", crack, 0.7)))
        base = rgb if "rgb" in p else PAL["asphalt"]
        t.base(t.ramp(tone, [(0.0, shade(base, 0.62)), (0.5, base), (1.0, shade(base, 1.35))]))
        t.rough(_rough_var(t, patch, 0.82, 0.94))
    elif kind == "paving":                      # 40 cm blocks: grout + per-block tone
        mortar, var = t.brick(t.obj(), p["scale"], 0.5, 0.5, 0.025)
        dirt = t.noise(t.obj(), 0.8, 2.0, 0.5)
        tile = t.math("MULTIPLY", t.math("ADD", t.math("MULTIPLY", var, 0.55), t.math("MULTIPLY", dirt, 0.45)), 0.74)
        f = t.math("ADD", t.math("MULTIPLY", tile, t.math("SUBTRACT", 1.0, mortar)), mortar, clamp=True)
        c = rgb
        t.base(t.ramp(f, [(0.0, shade(c, 0.93)), (0.37, c), (0.74, shade(c, 1.07)), (0.75, shade(c, 0.78)),
                          (1.0, shade(c, 0.74))]))
        t.rough(0.86)
        t.bump(t.math("SUBTRACT", 1.0, mortar), 0.02)
    elif kind == "brick":                       # 25 x 6.5 cm courses, scale tuned so one brick stays >= 12 px
        mortar, var = t.brick(t.wall(), 2.0, 0.5, 0.13, 0.025)
        soot = t.noise(t.obj(), 0.6, 2.0, 0.5)
        tone = t.math("MULTIPLY", t.math("ADD", t.math("MULTIPLY", var, 0.6), t.math("MULTIPLY", soot, 0.4)), 0.74)
        f = t.math("ADD", t.math("MULTIPLY", tone, t.math("SUBTRACT", 1.0, mortar)), mortar, clamp=True)
        t.base(t.ramp(f, [(0.0, shade(rgb, 0.80)), (0.37, rgb), (0.74, shade(rgb, 1.10)),
                          (0.75, mix(rgb, (200, 194, 184), 0.6)), (1.0, mix(rgb, (184, 178, 168), 0.6))]))
        t.rough(0.86)
        t.bump(t.math("SUBTRACT", 1.0, mortar), 0.06)
    elif kind == "concrete":                    # large stains + formwork lines (no pores)
        stain = t.noise(t.obj(), 0.9, 2.0, 0.5)
        form = t.math("GREATER_THAN", t.wave(t.wall(), 0.9, 0.0, 0.0, "Y"), 0.96)
        tone = t.math("SUBTRACT", stain, t.math("MULTIPLY", form, 0.3))
        t.base(t.ramp(tone, [(0.0, shade(rgb, 0.84)), (0.5, rgb), (1.0, shade(rgb, 1.06))]))
        t.rough(_rough_var(t, stain, 0.74, 0.86))
        t.bump(t.math("SUBTRACT", 1.0, form), 0.03)
    elif kind == "plaster":                     # painted facade, soft stains only
        stain = t.noise(t.obj(), 0.7, 2.0, 0.5)
        t.base(t.ramp(stain, [(0.0, shade(rgb, 0.90)), (0.55, rgb), (1.0, shade(rgb, 1.04))]))
        t.rough(0.80)
    elif kind == "cardboard":                   # Wave 38 + one Noise (§6-1 table)
        flute = t.wave(t.wall(), 38.0, 0.0, 0.0, "X")
        blot = t.noise(t.obj(), 2.0, 2.0, 0.5)
        tone = t.math("ADD", t.math("MULTIPLY", blot, 0.8), t.math("MULTIPLY", flute, 0.2))
        t.base(t.ramp(tone, [(0.0, shade(rgb, 0.80)), (0.5, rgb), (1.0, shade(rgb, 1.10))]))
        t.rough(0.84)
        t.bump(flute, 0.04)
    elif kind == "wood":                        # wide plank bands, no fine grain
        o = t.obj()
        band = t.wave(o, 1.6, 4.0, 1.0, "X")
        knot = t.noise(o, 2.5, 2.0, 0.5)
        tone = t.math("ADD", t.math("MULTIPLY", band, 0.7), t.math("MULTIPLY", knot, 0.3))
        t.base(t.ramp(tone, [(0.0, shade(rgb, 0.78)), (0.5, rgb), (1.0, shade(rgb, 1.10))]))
        t.rough(_rough_var(t, knot, 0.70, 0.84))
        t.bump(band, 0.03)
    elif kind in ("metal", "corrugated"):       # painted metal: matte 0.65-0.85; exposed metal: metallic>0.5
        wear = t.noise(t.obj(), 1.5, 2.0, 0.5)
        metallic = p.get("metallic", 0.0)
        t.base(t.ramp(wear, [(0.0, shade(rgb, 0.86)), (1.0, rgb)]))
        t.metal(metallic)
        lo, hi = (0.40, 0.60) if metallic >= 0.5 else (0.65, 0.85)
        t.rough(_rough_var(t, wear, lo, hi))
        if kind == "corrugated":
            t.bump(t.wave(t.wall(), 6.0, 0.0, 0.0, "Y"), 0.3, 0.03)
    elif kind == "plastic":
        t.base(lin(rgb))
        t.rough(p.get("rough", 0.5))
    elif kind == "glass":                       # 3 window types (§6-4); no transmission
        tone = p.get("tone", "dark")
        rgb = {"dark": (30, 40, 62), "mid": (110, 126, 140), "warm": (255, 190, 120)}[tone]
        refl = t.noise(t.obj(), 0.4, 2.0, 0.5)
        if tone == "mid":
            t.base(t.ramp(refl, [(0.0, (92, 108, 124)), (1.0, (126, 142, 156))]))
            t.rough(0.22)
        elif tone == "warm":
            t.base(lin((70, 54, 40)))
            t.rough(0.25)
        else:
            t.base(t.ramp(refl, [(0.0, (20, 28, 46)), (1.0, (46, 60, 84))]))
            t.rough(0.14)
        if p.get("lit", 0) > 0:
            t.emit(kelvin(p.get("kelvin", 3200)), p["lit"])
    elif kind == "paint":                       # road markings, worn
        worn = t.math("GREATER_THAN", t.noise(t.obj(), 4.0, 2.0, 0.5), 0.66)
        t.base(t.ramp(worn, [(0.0, rgb), (1.0, (100, 100, 104))], constant=True))
        t.rough(0.85)
    elif kind == "canvas":
        t.base(t.ramp(t.wave(t.obj(), 3.0, 0.0, 0.0, "X"), [(0.0, shade(rgb, 0.90)), (1.0, rgb)]))
        t.rough(0.80)
    elif kind == "foliage":
        t.base(t.ramp(t.math("GREATER_THAN", t.noise(t.obj(), 1.6, 2.0, 0.5), 0.5),
                      [(0.0, shade(rgb, 0.86)), (1.0, shade(rgb, 1.06))], constant=True))
        t.rough(0.82)
    elif kind == "bark":
        t.base(t.ramp(t.wave(t.obj(), 4.0, 2.0, 1.0, "Z"), [(0.0, shade(rgb, 0.70)), (1.0, rgb)]))
        t.rough(0.88)
    elif kind == "grass":
        t.base(t.ramp(t.noise(t.obj(), 0.25, 2.0, 0.5), [(0.0, shade(rgb, 0.85)), (1.0, rgb)]))
        t.rough(0.90)
    elif kind == "lamp":
        t.base(lin(rgb))
        t.emit(rgb, p.get("strength", 0.0))
        t.rough(0.3)
    elif kind == "_sky":                        # camera-only backdrop, vertical gradient (z0 bottom .. z1 top)
        z = t.axis("Z")
        fac = t.math("MULTIPLY", t.math("SUBTRACT", z, p["z0"]), 1.0 / max(1e-3, p["z1"] - p["z0"]), clamp=True)
        stops = [(pos, c) for pos, c in p["stops"]]
        col = t.ramp(fac, stops)
        t.base(lin((0, 0, 0)))
        t.rough(1.0)
        t.emit(None, 1.0, color_socket=col)
        rgb = stops[-1][1]
    elif kind == "_flat":                       # camera-only silhouette: exact colour, no lighting
        t.base(lin((0, 0, 0)))
        t.rough(1.0)
        t.emit(rgb, p.get("strength", 1.0))
    elif kind == "_shadow":                     # contact shadow: opacity = Object.color red channel
        info = t.new("ShaderNodeObjectInfo")
        bw = t.new("ShaderNodeRGBToBW")
        t.link(info.outputs["Color"], bw.inputs["Color"])
        t.link(bw.outputs["Val"], t.bsdf.inputs["Alpha"])
        t.base(lin(rgb))
        t.rough(1.0)
        try:
            m.blend_method = "BLEND"          # EEVEE only; Cycles reads Alpha directly
        except Exception:
            pass
    else:                                       # "matte": flat colour (creature, signs, crowd)
        t.base(lin(rgb))
        t.rough(p.get("rough", 0.6))
    PREVIEW_RGB[m.name] = rgb
    return m


def M(kind, **params):
    """cached material. Colours must come from a palette list (no continuous random colours)."""
    key = (kind, tuple(sorted((k, tuple(map(tuple, v)) if k == "stops" else v) for k, v in params.items())))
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
    me.polygons.foreach_set("use_smooth", [False] * n)     # flat shading (§2-4)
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


# =============================================================== 3. generators: buildings and windows
def wall_material(rnd, far=False):
    if far:
        return M("matte", rgb=rnd.choice(FAR_WALLS), rough=0.9), "matte"
    style = rnd.choices(["brick", "plaster", "concrete"], weights=[3, 4, 3])[0]
    i = rnd.randrange(len(WALL_STYLES[style]))
    return M(style, rgb=WALL_STYLES[style][i]), style


def _wb(g, axis, face, wall, u, n, z, su, sn, sz, mat):
    """box on a facade. axis 'x': facade along X at y=wall, outward normal face*Y. 'y': along Y at x=wall."""
    if axis == "x":
        g.box((u, wall + face * n, z), (su, sn, sz), mat)
    else:
        g.box((wall + face * n, u, z), (sn, su, sz), mat)


def _window_plan(rnd, grids, lit_ratio, wcfg):
    """grids: list of (rows, cols). Returns per-grid 2D lists of (type, variant).
    type: dark / mid / warm(lit). lit count = round(ratio*N) per building; 3 adjacent equal combos are broken (§6-4)."""
    cells = [(gi, r, c) for gi, (rows, cols) in enumerate(grids) for r in range(rows) for c in range(cols)]
    n = len(cells)
    lit = set(rnd.sample(range(n), int(round(lit_ratio * n)))) if n else set()
    vp = wcfg.get("variant_p", {"blind": 0.25, "curtain": 0.2})
    out = [[[None] * cols for _ in range(rows)] for rows, cols in grids]
    for i, (gi, r, c) in enumerate(cells):
        tp = "warm" if i in lit else ("dark" if rnd.random() < 0.55 else "mid")
        x = rnd.random()
        var = "blind" if x < vp.get("blind", 0) else ("curtain" if x < vp.get("blind", 0) + vp.get("curtain", 0) else None)
        out[gi][r][c] = [tp, var]
    flip = {"dark": "mid", "mid": "dark"}
    for grid in out:                           # break runs of 3 identical combos (rows, then columns)
        rows, cols = len(grid), len(grid[0]) if grid else 0
        for r in range(rows):
            for c in range(2, cols):
                if grid[r][c] == grid[r][c - 1] == grid[r][c - 2]:
                    cell = grid[r][c - 1]
                    if cell[0] in flip:
                        cell[0] = flip[cell[0]]
                    else:
                        cell[1] = None if cell[1] else "blind"
        for c in range(cols):
            for r in range(2, rows):
                if grid[r][c] == grid[r - 1][c] == grid[r - 2][c]:
                    cell = grid[r - 1][c]
                    if cell[0] in flip:
                        cell[0] = flip[cell[0]]
                    else:
                        cell[1] = None if cell[1] else "curtain"
    return out


def _window(g, axis, face, wall, u, zc, ww, wh, kind, var, mats, ft, sill_p, slats):
    """one window: 4-bar frame (thickness ft), recessed glass, sill protruding sill_p, optional blind/curtain,
    centre mullion on wide windows. ~84-160 tris."""
    fr, sill, glass = mats["frame"], mats["sill"], mats[kind]
    d = 0.08                                                     # frame depth out of the wall
    _wb(g, axis, face, wall, u, d / 2, zc + wh / 2 + ft / 2, ww + 2 * ft, d, ft, fr)
    _wb(g, axis, face, wall, u, d / 2, zc - wh / 2 - ft / 2, ww + 2 * ft, d, ft, fr)
    _wb(g, axis, face, wall, u - ww / 2 - ft / 2, d / 2, zc, ft, d, wh, fr)
    _wb(g, axis, face, wall, u + ww / 2 + ft / 2, d / 2, zc, ft, d, wh, fr)
    if ww > 1.15:
        _wb(g, axis, face, wall, u, d / 2 - 0.005, zc, ft * 0.7, d - 0.01, wh, fr)
    _wb(g, axis, face, wall, u, 0.025, zc, ww, 0.03, wh, glass)  # glass recessed 0.04 behind the frame face
    _wb(g, axis, face, wall, u, (d + sill_p) / 2, zc - wh / 2 - ft - 0.035, ww + 2 * ft + 0.12, d + sill_p, 0.07, sill)
    if var == "blind":                                           # 4-8 horizontal slats over the top 55 %
        top, span = zc + wh / 2, wh * 0.55
        for k in range(slats):
            zz = top - span * (k + 0.5) / slats
            _wb(g, axis, face, wall, u, 0.046, zz, ww * 0.98, 0.012, span / slats * 0.55, mats["blind"])
    elif var == "curtain":                                       # two side panels
        cw = ww * 0.27
        for s in (-1, 1):
            _wb(g, axis, face, wall, u + s * (ww / 2 - cw / 2), 0.046, zc, cw, 0.012, wh * 0.98, mats["curtain"])


def building(rnd, name, x, y, w, d, floors, cfg=None, far=False, accent=False, height=None):
    """one building = one object. Front facade faces -Y (camera side). Origin at front-centre ground.
    far=True: background silhouette (one low-contrast tone, parapet only, exact `height` if given).
    Returns (object, height of the main roof)."""
    cfg = cfg or {}
    wcfg = cfg.get("windows", {})
    lit_ratio = wcfg.get("lit_ratio", cfg.get("window_lit_ratio", LOOK.get("_lit", 0.15)))
    emis = min(wcfg.get("emission_max", 1.2), cfg.get("window_emission", 1.0))
    side = cfg.get("side", 1)                       # +1: +X side is the one the camera sees (azimuth > 0)
    g = Geo()
    wmat, style = wall_material(rnd, far)
    roofm = wmat if far else M("concrete", rgb=PAL["concrete"])
    mats = {
        "frame": M("plastic", rgb=rnd.choice(TRIM), rough=0.55),
        "sill": M("concrete", rgb=PAL["light"]),
        "dark": M("glass", tone="dark", lit=0),
        "mid": M("glass", tone="mid", lit=0),
        "warm": M("glass", tone="warm", lit=round(emis, 2), kelvin=wcfg.get("warm_kelvin", 3200)),
        "blind": M("matte", rgb=PAL["light"], rough=0.7),
        "curtain": M("canvas", rgb=rnd.choice([PAL["teal"], PAL["brick"], PAL["light"]])),
    }
    painted = M("metal", rgb=PAL["shadow"], metallic=0.0)
    ft = rnd.uniform(0.04, 0.08)                    # frame thickness (variant)
    sill_p = rnd.uniform(0.03, 0.06)                # sill protrusion (variant)
    slats = rnd.randint(4, 8)
    fh_ground, fh = 3.6, 3.0
    ch = 0.01 * min(w, d)                           # bevel ~1 % of the smallest side (§5-2)

    tiers = [(w, d, floors, 0.0)]
    if floors >= 4 and rnd.random() < 0.5 and not far:
        k = 1 if floors == 4 else rnd.randint(1, 2)
        inset = rnd.uniform(1.0, 1.6)
        tiers = [(w, d, floors - k, 0.0), (w - 2 * inset, d - inset, k, inset)]
    z = 0.0
    for ti, (tw, td, tf, inset) in enumerate(tiers):
        th = (fh_ground + (tf - 1) * fh) if ti == 0 else tf * fh
        if far and height is not None:
            th = max(2.0, height - 0.6)
        yc = inset + td / 2
        g.cbox((0, yc, z + th / 2), (tw, td, th), ch, wmat)
        if far:
            pass                                    # background: no windows, no bands (§7-3 simplify)
        else:
            z0 = z + (fh_ground if ti == 0 else 0.0)
            nfl = tf - (1 if ti == 0 else 0)
            ww = rnd.uniform(1.10, 1.35)            # 1.2-1.5x a real 0.9 x 1.2 m window
            wh = rnd.uniform(1.45, 1.75)
            cols = max(2, min(5, int((tw - 0.6) / (ww + 0.9))))
            scols = max(1, min(3, int((td - 1.0) / (ww + 1.2))))
            if nfl > 0:
                plan = _window_plan(rnd, [(nfl, cols), (nfl, scols)], lit_ratio, wcfg)
                for r in range(nfl):
                    zc = z0 + r * fh + fh * 0.55
                    for c in range(cols):
                        u = -tw / 2 + 0.5 + (tw - 1.0) * (c + 0.5) / cols
                        kind, var = plan[0][r][c]
                        _window(g, "x", -1, inset, u, zc, ww, wh, kind, var, mats, ft, sill_p, slats)
                    for c in range(scols):
                        u = inset + 0.6 + (td - 1.2) * (c + 0.5) / scols
                        kind, var = plan[1][r][c]
                        _window(g, "y", side, side * tw / 2, u, zc, ww * 0.9, wh, kind, var, mats, ft, sill_p, slats)
        z += th
        pt, ph = 0.22, 0.6                          # parapet on every roof edge
        g.box((0, inset + pt / 2, z + ph / 2), (tw, pt, ph), roofm)
        g.box((0, inset + td - pt / 2, z + ph / 2), (tw, pt, ph), roofm)
        g.box((-tw / 2 + pt / 2, yc, z + ph / 2), (pt, td, ph), roofm)
        g.box((tw / 2 - pt / 2, yc, z + ph / 2), (pt, td, ph), roofm)
    top_w, top_d, _, top_in = tiers[-1]
    if not far:                                     # rooftop structure (tank / AC / stair house) + antenna
        r = rnd.random()
        cx, cy = rnd.uniform(-top_w / 4, top_w / 4), top_in + top_d * rnd.uniform(0.45, 0.7)
        tank = M("metal", rgb=PAL["light"], metallic=0.0)
        if r < 0.35:
            for lx in (-0.5, 0.5):
                for ly in (-0.5, 0.5):
                    g.box((cx + lx, cy + ly, z + 0.5), (0.12, 0.12, 1.0), painted)
            g.cyl((cx, cy, z + 1.0), 0.85, 1.5, tank, seg=12)
        elif r < 0.7:
            for i in range(rnd.randint(2, 4)):
                g.cbox((cx + (i - 1.5) * 1.1, cy, z + 0.35), (0.9, 0.6, 0.7), 0.02, tank)
        else:
            g.cbox((cx, cy, z + 1.3), (2.4, 2.4, 2.6), 0.03, wmat)
            g.box((cx, cy - 1.22, z + 1.0), (0.9, 0.06, 2.0), painted)
        if rnd.random() < 0.5:
            g.box((cx + 1.6, cy + 0.6, z + 1.6), (0.07, 0.07, 3.2), painted)
            g.box((cx + 1.6, cy + 0.6, z + 2.8), (1.2, 0.06, 0.06), painted)
        if accent:                                  # accent shop: painted shutter + awning + sign (one storefront)
            rnd.random()
            g.box((0, -0.05, 1.35), (w * 0.7, 0.1, 2.7), M("corrugated", rgb=ACCENT_RGB, metallic=0.0))
        elif rnd.random() < 0.45:                   # ground floor: shutter or shopfront
            g.box((0, -0.05, 1.35), (w * 0.7, 0.1, 2.7), M("corrugated", rgb=PAL["concrete"], metallic=0.0))
        else:
            g.box((0, -0.04, 1.3), (w * 0.72, 0.08, 2.3), mats["dark" if rnd.random() < 0.6 else "mid"])
            g.box((0, -0.06, 1.3), (0.08, 0.12, 2.3), mats["frame"])
        aw_rgb = ACCENT_RGB if accent else rnd.choice(AWNING)  # only ONE accent building per set (§7-2)
        aw_d = 1.8 if accent else 1.3
        g.box((0, -aw_d / 2 + 0.05, 3.05), (w * 0.8, aw_d, 0.1), M("canvas", rgb=aw_rgb), rot=(-18, 0, 0))
        sign = M("paint", rgb=ACCENT_RGB) if accent else M("plastic", rgb=rnd.choice(SIGN), rough=0.6)
        g.box((0, -0.06, 3.55 if accent else 3.4), (w * 0.72, 0.14, 0.9 if accent else 0.5), sign)
        px = rnd.choice([-1, 1]) * (w / 2 - 0.3)    # drain pipe
        g.cyl((px, -0.1, 0), 0.08, z, painted, seg=6)
    ob = make_object(name, g, (x, y, 0))
    return ob, z


def city_block(rnd, x0, x1, y_front, cfg=None, depth=(7, 10), floors=(2, 5), prefix="bld", far=False,
               heights=None, accent_x=None, gap_p=0.0, y_jitter=(0.0, 0.6), floors_fn=None, height_fn=None):
    """fill frontage x0..x1 with buildings. floors=(min,max) or heights=(h0,h1) in metres (far rows).
    accent_x: the building whose span covers this x gets the accent awning. gap_p: chance to leave a lot empty
    (far skyline: sky shows between towers). floors_fn(x_centre) -> (min, max) overrides floors per lot
    (used to cancel the 40 deg diagonal so the sky band stays open). height_fn(x0, x1, y, d, rnd) -> metres
    (far skyline sized from the camera). Records footprints in
    LAYOUT['blocks'][prefix] = [(x0, x1, y0, y1, 0, top_z)] for framing. Returns [(obj, x, width, height)]."""
    out = []
    feet = []
    x = x0
    i = 0
    while x < x1 - 3:
        w = min(rnd.uniform(5.0, 9.0), x1 - x)
        d = rnd.uniform(*depth)
        yy = y_front + rnd.uniform(*y_jitter)
        hh = None
        if height_fn:
            hh = height_fn(x, x + w, yy, d, rnd)
            fl = max(1, int(round((hh - 0.6) / 3.0)))
        elif heights:
            hh = rnd.uniform(*heights)
            fl = max(1, int(round((hh - 0.6) / 3.0)))
        else:
            fl = rnd.randint(*(floors_fn(x + w / 2) if floors_fn else floors))
        acc = accent_x is not None and x <= accent_x < x + w
        if gap_p and not acc and rnd.random() < gap_p:
            x += w
            continue
        t0 = STATS["tris"]
        ob, h = building(rnd, f"{prefix}_{i:02d}", x + w / 2, yy, w - 0.3, d, fl, cfg, far, accent=acc,
                         height=hh if far else None)
        out.append((ob, x + w / 2, w, h))
        feet.append((x + 0.15, x + w - 0.15, yy, yy + d, 0.0, h + 0.6))
        LAYOUT.setdefault("objs", {}).setdefault(prefix, []).append((ob, feet[-1], STATS["tris"] - t0, acc))
        if acc:
            LOG.append(f"[rb] accent awning on {prefix}_{i:02d}")
        x += w
        i += 1
    LAYOUT["blocks"][prefix] = feet
    return out


def trim_block(prefix, x0, x1):
    """remove buildings of a row that do not lie inside x0..x1 (finite diorama set). Uses bpy.data only."""
    global CAPTURE
    keep_feet, keep_objs, gone = [], [], 0
    for ob, foot, tris, acc in LAYOUT.get("objs", {}).get(prefix, []):
        if foot[0] >= x0 - 0.2 and foot[1] <= x1 + 0.2:
            keep_feet.append(foot)
            keep_objs.append((ob, foot, tris, acc))
            continue
        me = ob.data
        name = ob.name
        bpy.data.objects.remove(ob, do_unlink=True)
        try:
            bpy.data.meshes.remove(me)
        except Exception:
            pass
        STATS["objects"] -= 1
        STATS["tris"] -= tris
        gone += 1
        if CAPTURE is not None:
            CAPTURE[:] = [c for c in CAPTURE if c[0] != name]
        if acc:
            LOG.append(f"[rb] WARNING accent building {name} trimmed away")
    LAYOUT["blocks"][prefix] = keep_feet
    LAYOUT["objs"][prefix] = keep_objs
    LOG.append(f"[rb] trim {prefix}: kept {len(keep_feet)}, removed {gone} outside x {x0:.1f}..{x1:.1f}")
    return keep_feet


def plinth(rnd, x0, x1, y0, y1, depth=0.2, faces=("-y", "+x"), seg=(0.8, 1.8)):
    """diorama base (master §2-4): solid slab under the set + an irregular 3-tone cross-section (concrete /
    soil / rock) on the faces the camera sees. Total thickness `depth` (0.15-0.25 m) varies per segment."""
    g = Geo()
    tones = [M("concrete", rgb=PAL["concrete"]), M("matte", rgb=PAL["wood"], rough=0.9),
             M("matte", rgb=PAL["shadow"], rough=0.9)]
    top = -0.2
    g.box(((x0 + x1) / 2, (y0 + y1) / 2, top - depth * 0.45), (x1 - x0, y1 - y0, depth * 0.9), tones[2])

    def strip(a, b, along):
        t = a
        while t < b - 1e-6:
            L = min(b - t, rnd.uniform(*seg))
            tot = depth * rnd.uniform(0.75, 1.25)
            th = [tot * 0.25, tot * rnd.uniform(0.25, 0.4)]
            th.append(tot - th[0] - th[1])
            z = top
            for k, h in enumerate(th):
                zc = z - h / 2
                if along == "x":
                    yy = y0 - 0.02 if "-y" in faces else y1 + 0.02
                    g.box((t + L / 2, yy, zc), (L, 0.04, h), tones[k])
                else:
                    xx = x1 + 0.02 if "+x" in faces else x0 - 0.02
                    g.box((xx, t + L / 2, zc), (0.04, L, h), tones[k])
                z -= h
            t += L
    if "-y" in faces or "+y" in faces:
        strip(x0, x1, "x")
    if "+x" in faces or "-x" in faces:
        strip(y0, y1, "y")
    return make_object("plinth", g)


# =============================================================== street, props
def street(rnd, cfg=None):
    """asphalt road along X, centre line, edge lines, crosswalk, curbs, sidewalks. The shop-side sidewalk runs
    from the curb to cfg['front_y'] and is split in 3 pieces with different block scale (§6-3)."""
    cfg = cfg or {}
    yc, rw = cfg.get("road_y", 5.5), cfg.get("road_width", 7.0)
    y_near, y_far = yc + rw / 2, yc - rw / 2           # near = shop side (+Y)
    front = cfg.get("front_y", 12.0)
    sx0, sx1 = cfg.get("set_x", (-80.0, 80.0))          # finite diorama: everything ends at the set edge
    L, xm = sx1 - sx0, (sx0 + sx1) / 2
    side_z = cfg.get("sidewalk_z", 0.15)
    g = Geo()
    y0, y1 = cfg.get("ground_y", (-40.0, 38.0))        # ground ENDS: past it the ortho rays reach the sky
    g.box((xm, (y0 + y1) / 2, -0.06), (L, y1 - y0, 0.1), M("grass", rgb=PAL["moss"]))
    g.box((xm, yc, -0.1), (L, rw, 0.2), M("asphalt", rgb=PAL["asphalt"]))
    pave = PAL["concrete"]
    cuts = [sx0, sx0 + L * 0.3, sx0 + L * 0.62, sx1]
    for k, sc in enumerate((1.15, 1.25, 1.38)):          # 3 pieces, different block scale (§6-3)
        a, b = cuts[k], cuts[k + 1]
        g.box(((a + b) / 2, (y_near + front + 1.5) / 2, side_z / 2 - 0.05), (b - a, front + 1.5 - y_near, side_z + 0.1),
              M("paving", rgb=pave, scale=sc))
    nf = max(0.5, y_far - y0)
    g.box((xm, y_far - nf / 2, side_z / 2 - 0.05), (L, nf, side_z + 0.1), M("paving", rgb=pave, scale=1.1))
    curb = M("concrete", rgb=PAL["light"])
    for yy in (y_near + 0.15, y_far - 0.15):
        g.box((xm, yy, side_z / 2 + 0.005), (L, 0.3, side_z + 0.03), curb)
    make_object("ground", g)
    pm = Geo()
    white = M("paint", rgb=PAL["light"])
    yellow = white          # centre line kept neutral: no saturated background colour (§7-2)
    cw0, cw1 = cfg.get("crosswalk_x", (-2.2, 2.2))
    x = sx0
    while x < sx1 - 3.0:
        if not (cw0 - 1.0 < x + 3.0 and x < cw1 + 1.0):
            pm.box((x + 1.5, yc - 0.14, 0.004), (3.0, 0.16, 0.012), yellow)
            pm.box((x + 1.5, yc + 0.14, 0.004), (3.0, 0.16, 0.012), yellow)
        x += 3.0
    for yy in (y_near - 0.35, y_far + 0.35):
        pm.box((xm, yy, 0.004), (L, 0.16, 0.012), white)
    n = int(rw / 0.9)
    for k in range(n):
        yy = y_far + 0.6 + k * (rw - 1.2) / max(1, n - 1)
        pm.box(((cw0 + cw1) / 2, yy, 0.005), (cw1 - cw0, 0.45, 0.012), white)
    for xx in (cw0 - 0.5, cw1 + 0.5):
        pm.box((xx, yc + (rw / 4 if xx < 0 else -rw / 4), 0.005), (0.3, rw / 2 - 0.4, 0.012), white)
    make_object("markings", pm)
    return {"y_near": y_near, "y_far": y_far, "side_z": side_z}


def street_lamp(rnd, name, x, y, z=0.15, strength=0.0, face=-1):
    g = Geo()
    pole = M("metal", rgb=PAL["shadow"], metallic=0.0)
    g.cyl((0, 0, 0), 0.13, 0.3, pole, seg=8)
    g.cyl((0, 0, 0.3), 0.08, 5.2, pole, seg=8)
    g.box((0, face * 0.55, 5.4), (0.09, 1.2, 0.09), pole)
    g.cbox((0, face * 1.1, 5.32), (0.38, 0.62, 0.17), 0.04, pole)
    g.box((0, face * 1.1, 5.22), (0.28, 0.5, 0.04), M("lamp", rgb=(255, 236, 200), strength=round(strength, 2)))
    return make_object(name, g, (x, y, z))


def bollard(rnd, name, x, y, z=0.15):
    g = Geo()
    g.cyl((0, 0, 0), 0.11, 0.85, M("metal", rgb=PAL["concrete"], metallic=0.85), seg=8)   # exposed metal: small prop
    g.cyl((0, 0, 0.62), 0.116, 0.1, M("paint", rgb=PAL["light"]), seg=8)
    return make_object(name, g, (x, y, z))


def tree(rnd, name, x, y, z=0.15):
    """trunk + 2-3 crown blocks (crown ratio 0.7-1.4, 20-80 faces each), low-saturation greens only."""
    g = Geo()
    h = rnd.uniform(1.6, 2.2)
    g.cyl((0, 0, 0), 0.16, h, M("bark", rgb=PAL["shadow"]), seg=7)
    leaf = M("foliage", rgb=rnd.choice(TREE_GREENS))
    for i in range(rnd.randint(2, 3)):
        r = rnd.uniform(0.85, 1.25)
        g.ico((rnd.uniform(-0.3, 0.3), rnd.uniform(-0.3, 0.3), h + r * 0.6 + i * 0.5), r, leaf, sub=1,
              scale=(1, 1, rnd.uniform(0.8, 1.05)), rot=(0, 0, rnd.uniform(0, 60)))
    g.box((0, 0, 0.03), (1.2, 1.2, 0.06), M("metal", rgb=PAL["shadow"], metallic=0.0))
    return make_object(name, g, (x, y, z))


def utility_poles(rnd, name, xs, y, z=0.15, height=8.0):
    """row of concrete poles with cross arms and two wires (one object). Wires 6 cm so they stay >= 3 px."""
    g = Geo()
    con = M("concrete", rgb=PAL["concrete"])
    met = M("metal", rgb=PAL["shadow"], metallic=0.0)
    for x in xs:
        g.cyl((x, 0, 0), 0.17, height, con, seg=8, r_top=0.13)
        g.box((x, 0, height - 0.6), (0.12, 1.8, 0.12), met)
        for dy in (-0.7, 0, 0.7):
            g.cyl((x, dy, height - 0.54), 0.05, 0.14, M("plastic", rgb=PAL["light"], rough=0.5), seg=6)
    for dy in (-0.7, 0.7):
        g.box(((xs[0] + xs[-1]) / 2, dy, height - 0.42), (xs[-1] - xs[0], 0.06, 0.06), met)
    return make_object(name, g, (0, y, z))


def bench(rnd, name, x, y, z=0.15, rz=0.0):
    g = Geo()
    wood = M("wood", rgb=PAL["wood"])
    met = M("metal", rgb=PAL["shadow"], metallic=0.0)
    for i in range(3):
        g.box((0, -0.18 + i * 0.18, 0.45), (1.6, 0.14, 0.05), wood)
    g.box((0, 0.26, 0.75), (1.6, 0.05, 0.3), wood)
    for sx in (-0.65, 0.65):
        g.box((sx, 0.0, 0.22), (0.06, 0.5, 0.44), met)
    return make_object(name, g, (x, y, z), (0, 0, rz))


def planter(rnd, name, x, y, z=0.15):
    g = Geo()
    g.cbox((0, 0, 0.3), (1.4, 0.7, 0.6), 0.02, M("concrete", rgb=PAL["concrete"]))
    leaf = M("foliage", rgb=rnd.choice(TREE_GREENS))
    for i in range(3):
        g.ico((-0.4 + i * 0.4, 0, 0.75), 0.32, leaf, sub=1, scale=(1, 0.9, 0.8))
    return make_object(name, g, (x, y, z))


def props(rnd, area, keep_out, cfg=None, curb_y=None, face=-1):
    """scatter props on a sidewalk. area=(x0,x1,y0,y1); keep_out=list of (x0,x1,y0,y1).
    curb_y: lamps/bollards line (default y0+0.6)."""
    cfg = cfg or {}
    z = cfg.get("sidewalk_z", 0.15)
    x0, x1, y0, y1 = area
    cy = y0 + 0.6 if curb_y is None else curb_y

    def free(x, y, pad=0.8):
        return all(not (a - pad < x < b + pad and c - pad < y < d + pad) for a, b, c, d in keep_out)

    made = []
    x = x0 + 2
    i = 0
    while x < x1 - 2:
        if free(x, cy):
            if i % 3 == 0:
                made.append(street_lamp(rnd, f"lamp_{i}", x, cy, z, cfg.get("lamp_emission", 0.0), face))
            else:
                made.append(bollard(rnd, f"bollard_{i}", x, cy - 0.1 * face, z))
        x += rnd.uniform(3.0, 4.5)
        i += 1
    for fn, n in ((tree, 5), (bench, 2), (planter, 3)):
        tries = k = 0
        while k < n and tries < 80:
            tries += 1
            px, py = rnd.uniform(x0, x1), rnd.uniform(y0 + 1.2, y1 - 0.6)
            if not free(px, py, 1.4):
                continue
            keep_out.append((px - 1, px + 1, py - 1, py + 1))
            if fn is bench:
                made.append(bench(rnd, f"bench_{k}", px, py, z, rz=rnd.choice([0, 180])))
            else:
                made.append(fn(rnd, f"{fn.__name__}_{k}", px, py, z))
            k += 1
    return made


# =============================================================== crowd (master §5-4)
def person_geo(rgb, head_rgb, look_up=False, h=1.7):
    """1.7 m silhouette facing +Y local: legs block, chamfered torso 0.4x0.25x0.9, two arms 0.08x0.08x0.55,
    head ico (d 0.22, 20 faces). No face, no fingers. ~100 tris."""
    k = h / 1.7
    g = Geo()
    body = M("matte", rgb=rgb, rough=0.75)
    legs = M("matte", rgb=PAL["shadow"], rough=0.8)
    head = M("matte", rgb=head_rgb, rough=0.7)
    lean = 7.0 if look_up else 0.0
    g.box((0, 0, 0.29 * k), (0.32 * k, 0.2 * k, 0.58 * k), legs)
    g.cbox((0, -0.02 * k if look_up else 0, 1.03 * k), (0.4 * k, 0.25 * k, 0.9 * k), 0.015 * k, body, rot=(-lean, 0, 0))
    for s in (-1, 1):
        g.box((s * 0.25 * k, 0, 1.18 * k), (0.08 * k, 0.08 * k, 0.55 * k), body, rot=(-lean, 0, s * 4))
    hy, hz = (-0.06 * k, 1.585 * k) if look_up else (0.0, 1.59 * k)
    g.ico((0, hy, hz), 0.11 * k, head, sub=0, rot=(-28 if look_up else 0, 0, 0))
    return g


def crowd(rnd, name, count, cfg=None, keep_out=(), view=None, face_to=None, avoid_screen=(), z=0.15, z_fn=None,
          instance=False):
    """count silhouettes. cfg = json 'crowd': x,y (world clamp), screen_y (feet rows, from top), colors,
    look_up_ratio, height, spacing. With `view` positions are sampled in SCREEN space and must stay outside
    `avoid_screen` rectangles (sx0, sy0, sx1, sy1), e.g. the caption box. z_fn(y) gives the ground height
    (road vs sidewalk). instance=True builds cfg['variants'] (default 6) template meshes and links the rest
    of the crowd to them, so 150-200 people cost 6 materials sets and one mesh per variant.
    Returns [objects]."""
    zf = z_fn or (lambda y: z)
    cfg = cfg or {}
    xr, yr = cfg.get("x", (-7, 7)), cfg.get("y", (2.5, 6.5))
    syr = cfg.get("screen_y", (0.66, 0.95))
    if view is not None and cfg.get("dist_range"):     # 화면 밴드 대신 카메라에서의 거리로 대역을 잡는다
        d0, d1 = cfg["dist_range"]                     # (pitch 가 달라도 같은 거리에 서게)
        hf = (-math.sin(math.radians(view.az)), math.cos(math.radians(view.az)))
        ys = [view.project((view.eye[0] + d * hf[0], view.eye[1] + d * hf[1], z))[1] for d in (d0, d1)]
        syr = (min(ys), max(ys))
        LOG.append(f"[rb] crowd distance band {d0:.0f}..{d1:.0f} m -> screen y {syr[0]:.3f}..{syr[1]:.3f}")
    sxr = cfg.get("screen_x", (0.06, 0.94))
    spacing = cfg.get("spacing", 0.9)
    h = cfg.get("height", 1.7)
    cols = CROWD_COLORS[:max(2, min(3, cfg.get("colors", 3)))]
    head_rgb = PAL["concrete"]
    n_up = int(round(count * cfg.get("look_up_ratio", 0.4)))

    def ok(x, y):
        if not (xr[0] <= x <= xr[1] and yr[0] <= y <= yr[1]):
            return False
        if any(a - 0.5 < x < b + 0.5 and c - 0.5 < y < d + 0.5 for a, b, c, d in keep_out):
            return False
        if any((x - px) ** 2 + (y - py) ** 2 < spacing ** 2 for px, py in spots):
            return False
        if view is not None and cfg.get("min_dist"):
            if (x - view.eye[0]) ** 2 + (y - view.eye[1]) ** 2 < float(cfg["min_dist"]) ** 2:
                return False
        if view is not None:
            fx, fy = view.project((x, y, zf(y)))
            hx, hy = view.project((x, y, zf(y) + h))
            if not (sxr[0] <= fx <= sxr[1] and syr[0] <= fy <= syr[1]):
                return False
            for a, b, c, d in avoid_screen:
                if a - 0.02 < fx < b + 0.02 and hy < d + 0.01 and fy > c:
                    return False
        return True

    spots = []
    for widen in range(4):                     # spec box first; widen by 1.5 m per step only if it cannot hold `count`
        tries = 0
        while len(spots) < count and tries < 3000:
            tries += 1
            if view is not None:
                p = view.ground(rnd.uniform(*sxr), rnd.uniform(*syr), z)
                x, y = p[0], p[1]
            else:
                x, y = rnd.uniform(*xr), rnd.uniform(*yr)
            if ok(x, y):
                spots.append((x, y))
        if len(spots) >= count:
            break
        xr = (xr[0] - 1.5, xr[1] + 1.5)
        yr = (yr[0] - 1.5, yr[1] + 1.5)
        LOG.append(f"[rb] crowd: widened world box to x {xr[0]:.1f}..{xr[1]:.1f} y {yr[0]:.1f}..{yr[1]:.1f}")
    if len(spots) < count:
        LOG.append(f"[rb] WARNING crowd placed {len(spots)}/{count} (area too small)")
    out = []
    order = list(range(len(spots)))
    rnd.shuffle(order)
    up = set(order[:n_up])
    tmpl = None
    if instance:
        nv = max(1, int(cfg.get("variants", 6)))
        tmpl = []
        for v in range(nv):                       # one mesh per (colour, pose) variant, then share it
            g = person_geo(cols[v % len(cols)], head_rgb, v % 2 == 1, h)
            ob = make_object(f"{name}_tpl{v}", g)
            tmpl.append((ob.data, g.tris, g))
            nm = ob.name
            bpy.data.objects.remove(ob, do_unlink=True)
            STATS["objects"] -= 1
            if CAPTURE is not None:
                CAPTURE[:] = [c for c in CAPTURE if c[0] != nm]
        LOG.append(f"[rb] crowd instanced: {nv} template meshes for {len(spots)} people")
    for i, (x, y) in enumerate(spots):
        rz = 0.0
        if face_to is not None:                   # face the event (+Y local -> towards face_to)
            rz = math.degrees(math.atan2(-(face_to[0] - x), face_to[1] - y)) + rnd.uniform(-12, 12)
        if instance:
            me, tris, tgeo = tmpl[i % len(tmpl)]
            o = bpy.data.objects.new(f"{name}_{i:03d}", me)
            o.location = (x, y, zf(y))
            o.rotation_euler = (0.0, 0.0, math.radians(rz))
            link(o)
            STATS["tris"] += tris
            if CAPTURE is not None:
                CAPTURE.append((o.name, tgeo, (x, y, zf(y)), (0.0, 0.0, rz)))
            out.append(o)
            continue
        g = person_geo(cols[i % len(cols)], head_rgb, i in up, h)
        out.append(make_object(f"{name}_{i:02d}", g, (x, y, zf(y)), (0, 0, rz)))
    LAYOUT["crowd"] = spots
    return out


# =============================================================== falling objects (master §9-4)
CRATE_KINDS = ("crate", "long_crate", "flat_box", "parcel", "drum")


def crate(rnd, name, kind, accent=False, accent_full=False):
    """one falling object centred at its own origin. accent=True paints its band/tape in the accent colour
    (the single event key object, §7-2). Returns (object, half_height, footprint_radius)."""
    g = Geo()
    acc = M("paint", rgb=ACCENT_RGB) if accent else None
    if kind in ("crate", "long_crate"):
        L = rnd.uniform(1.7, 2.1) if kind == "long_crate" else rnd.uniform(0.95, 1.1)
        W = rnd.uniform(0.85, 1.0)
        Hh = rnd.uniform(0.85, 1.0) if kind == "crate" else rnd.uniform(0.75, 0.9)
        plank = M("paint", rgb=ACCENT_RGB) if accent_full else M("wood", rgb=PAL["wood"])
        frame = M("wood", rgb=PAL["shadow"])
        g.cbox((0, 0, 0), (L, W, Hh), 0.01 * min(L, W, Hh), plank)
        t = 0.09
        for sx in (-1, 1):
            for sy in (-1, 1):
                g.box((sx * (L / 2 - t / 2 + 0.01), sy * (W / 2 - t / 2 + 0.01), 0), (t, t, Hh + 0.02), frame)
        for sz in (-1, 1):
            g.box((0, -(W / 2 + 0.01), sz * (Hh / 2 - t / 2)), (L, 0.04, t), frame)
            g.box((0, W / 2 + 0.01, sz * (Hh / 2 - t / 2)), (L, 0.04, t), frame)
            g.box((-(L / 2 + 0.01), 0, sz * (Hh / 2 - t / 2)), (0.04, W, t), frame)
            g.box((L / 2 + 0.01, 0, sz * (Hh / 2 - t / 2)), (0.04, W, t), frame)
        diag = math.degrees(math.atan2(Hh - 2 * t, L - 2 * t))
        dl = math.hypot(L - 2 * t, Hh - 2 * t)
        for sy in (-1, 1):
            g.box((0, sy * (W / 2 + 0.02), 0), (dl, 0.035, t * 0.9), frame, rot=(0, -diag, 0))
            if kind == "crate":
                g.box((0, sy * (W / 2 + 0.02), 0), (dl, 0.035, t * 0.9), frame, rot=(0, diag, 0))
        if acc:
            g.box((0, 0, 0), (L * 0.22, W + 0.07, Hh + 0.04), acc)
        half, rad = Hh / 2, 0.5 * math.hypot(L, W)
    elif kind in ("flat_box", "parcel"):
        L = rnd.uniform(0.9, 1.2) if kind == "flat_box" else rnd.uniform(0.6, 0.85)
        W = rnd.uniform(0.6, 0.9) if kind == "flat_box" else rnd.uniform(0.5, 0.7)
        Hh = rnd.uniform(0.28, 0.4) if kind == "flat_box" else rnd.uniform(0.45, 0.65)
        card = M("paint", rgb=ACCENT_RGB) if accent_full else M("cardboard", rgb=PAL["wood"])
        tape = acc or M("plastic", rgb=PAL["light"], rough=0.5)
        g.cbox((0, 0, 0), (L, W, Hh), 0.015, card)
        g.box((0, 0, Hh / 2 + 0.004), (L + 0.006, 0.09, 0.01), tape)
        g.box((L / 2 + 0.004, 0, Hh / 4), (0.01, 0.09, Hh / 2), tape)
        g.box((-L / 2 - 0.004, 0, Hh / 4), (0.01, 0.09, Hh / 2), tape)
        if kind == "parcel":
            g.box((L * 0.18, -W / 2 - 0.005, 0), (L * 0.36, 0.01, Hh * 0.4), M("matte", rgb=PAL["light"], rough=0.5))
        half, rad = Hh / 2, 0.5 * math.hypot(L, W)
    else:                                                   # drum, 12 faces
        r, Hh = rnd.uniform(0.28, 0.32), rnd.uniform(0.85, 0.95)
        body = M("paint", rgb=ACCENT_RGB) if accent_full else M("metal", rgb=rnd.choice(DRUM_COLORS), metallic=0.0)
        rim = M("metal", rgb=PAL["concrete"], metallic=0.0)
        g.cyl((0, 0, -Hh / 2), r, Hh, body, seg=12)
        for zz in (-Hh / 2 + 0.03, -Hh / 6, Hh / 6, Hh / 2 - 0.03):
            g.cyl((0, 0, zz - 0.02), r + 0.012, 0.04, acc if (acc and abs(zz) < 0.2) else rim, seg=12)
        g.cyl((r * 0.5, 0, Hh / 2), 0.04, 0.02, rim, seg=6)
        half, rad = Hh / 2, r
    ob = make_object(name, g, (0, 0, 0))
    return ob, half, rad


def contact_shadow(name, radius, rgb=(40, 48, 60)):
    """flat 16-gon disc on the ground; opacity is animated through Object.color (red channel)."""
    g = Geo()
    g.cyl((0, 0, 0), radius, 0.006, M("_shadow", rgb=rgb), seg=16)
    ob = make_object(name, g, (0, 0, 0))
    no_shadow(ob)
    return ob


def _fall_curve(k, kp=0.82):
    """normalised drop 0..1 for k 0..1: accelerates (ease-in) until kp, then keeps that top speed to impact."""
    a = 1.0 / (2 * kp - kp * kp)
    return a * k * k if k <= kp else a * kp * kp + 2 * a * kp * (k - kp)


def fall_bottom_at(frame, half, z_top, ground, f_land, fps, mcfg, f_start=1):
    """height of the object's bottom above the ground at `frame` (same curve as animate_fall, no keys)."""
    import random as _r
    keys = animate_fall(None, half, 0.0, 0.0, ground, z_top, f_land, fps, mcfg, _r.Random(0), f_start=f_start, dry=True)
    f = max([k for k in keys if k <= frame] or [min(keys)])
    loc, _, scl, _ = keys[f]
    return loc[2] - half * scl[2] - ground


def animate_fall(ob, half, x, y, ground, z_top, f_land, fps, mcfg, rnd, shadow=None, f_start=1, yaw=0.0,
                 f_end=None, dry=False):
    """master §9-4 fall: accelerated Z drop (keyed every frame), spin 5-12 deg/s that stops at impact,
    z-stretch with speed, squash on impact, bounce to `bounce` x drop height then ~0.35 of that, contact shadow
    radius 0.8->1.1 and opacity 0.25->0.45. All numbers from json motion.fall. Returns the last keyed frame."""
    st = mcfg.get("stretch", (1.08, 1.20))
    squash = mcfg.get("squash", 0.90)
    b1 = mcfg.get("bounce", 0.20)
    b2 = b1 * mcfg.get("damping", 0.35)
    spin = mcfg.get("spin_deg_per_s", (-12, 12))
    sx_sq = 1.0 + (1.0 - squash) * 0.6
    drop = z_top - (ground + half)
    T = max(1, f_land - f_start) / fps
    w = [rnd.choice((-1, 1)) * rnd.uniform(5, max(5.0, abs(spin[1]))) for _ in range(2)]  # x, y spin deg/s
    keys = {}

    def put(f, bottom, sz, sxy, rx, ry, shade_k=None):
        keys[f] = ((x, y, bottom + half * sz), (rx, ry, yaw), (sxy, sxy, sz), shade_k)

    for f in range(f_start, f_land):
        k = (f - f_start) / max(1, f_land - f_start)
        speed = (_fall_curve(min(1.0, k + 1e-3)) - _fall_curve(k)) / 1e-3      # 0..~1.6
        sz = 1.0 + (st[1] - 1.0) * min(1.0, speed / 1.6) if k > 0.05 else 1.0
        sz = max(sz, st[0]) if k > 0.3 else sz
        tleft = (f_land - f) / fps
        put(f, ground + drop * (1 - _fall_curve(k)), sz, 1.0, w[0] * tleft, w[1] * tleft)
    f = f_land                                                                    # impact: squash 3 frames
    for i, (sz, sxy) in enumerate(((squash, sx_sq), (squash + (1 - squash) * 0.35, 1 + (sx_sq - 1) * 0.5),
                                   (1.0, 1.0))):
        put(f + i, ground, sz, sxy, 0, 0)
    f += 2
    for hb in (b1 * drop, b2 * drop):                                            # bounces (physical timing)
        dur = 2.0 * math.sqrt(hb / max(drop, 1e-3)) * T * 1.0
        nf = max(4, int(round(dur * fps)))
        for j in range(1, nf + 1):
            u = j / nf
            put(f + j, ground + hb * 4 * u * (1 - u), 1.0 + 0.06 * (1 - abs(2 * u - 1)), 1.0, 0, 0)
        f += nf
        small = hb < b1 * drop
        put(f, ground, 1 - (1 - squash) * (0.4 if small else 0.7), 1 + (sx_sq - 1) * (0.4 if small else 0.7), 0, 0)
        put(f + 1, ground, 1.0, 1.0, 0, 0)
        f += 1
    last = f
    if dry:
        return keys
    for fr in sorted(keys):
        loc, rot, scl, _ = keys[fr]
        key_loc(ob, fr, loc)
        key_rot(ob, fr, rot)
        key_scale(ob, fr, scl)
    if shadow is not None:                                                        # contact shadow from height
        f_pre = f_land - int(round(0.2 * fps))
        h_ref = max(0.3, keys[max(f_start, f_pre)][0][2] - half - ground) if f_pre in keys else drop
        settle = int(round(0.3 * fps))
        end = f_end if f_end else last + settle
        for fr in range(f_start, end + 1):
            if fr in keys:
                hgt = keys[fr][0][2] - half * keys[fr][2][2] - ground
            else:
                hgt = 0.0
            if fr < f_pre:
                op, rad = 0.0, 0.8
            else:
                q = min(1.0, max(0.0, hgt / h_ref))
                op, rad = 0.45 - 0.20 * q, 1.1 - 0.3 * q
                if fr > last:                                                     # relax 0.3 s after the last bounce
                    v = min(1.0, (fr - last) / settle)
                    op, rad = 0.45 + (0.36 - 0.45) * v, 1.1 + (1.0 - 1.1) * v
            shadow.location = (x, y, ground + 0.004)
            shadow.scale = (rad, rad, 1.0)
            shadow.color = (op, op, op, 1.0)
            for path in ("location", "scale", "color"):
                shadow.keyframe_insert(path, frame=fr)
            ANIM.setdefault(shadow.name, {})[fr] = ((x, y, ground), (0, 0, 0), (rad, rad, 1.0), op)
    return last


# =============================================================== series character
def creature(name, height, loc, body_rgb=(30, 30, 36)):
    """빨간 버튼 공용 물음표 생명체 (shape fixed, size only). Origin at its feet. Returns the object."""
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


def creature_extent(h):
    """local bounding box (x0, x1, y0, y1, z0, z1) of creature(h)."""
    return (-0.47 * h, 0.47 * h, -0.42 * h, 0.42 * h, 0.0, 1.23 * h)


# =============================================================== sky: backdrop + clouds (master §2-4, §8-4)
def sky_backdrop(view, cfg=None, margin=3.0, depth=110.0):
    """camera-only quad far behind the set, perpendicular to the view, with a 3-stop vertical gradient
    (horizon lighter). An ORTHO camera sends parallel rays, so a world-colour gradient would look flat;
    the world shader stays a plain colour and only lights the scene."""
    cfg = cfg or {}
    tod = cfg.get("sky") or LOOK.get("_sky")
    top, midc, hor = (hexrgb(h) if isinstance(h, str) else tuple(h) for h in tod)
    if view.ortho:
        hw, hh = view.scale * view.aspect * margin / 2, view.scale * margin / 2
    else:                                          # PERSP: the quad must cover the frustum at that depth
        h = (view.dist + depth) * (36.0 / view.lens) * margin / 2
        hw, hh = h * view.aspect, h
    c = view.behind(0.5, 0.5, depth)
    r, u, f = view.r, view.u, view.f
    pts = []
    for sx, sy, sz in ((-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)):
        pts.append(tuple(c[i] + sx * hw * r[i] + sy * hh * u[i] + sz * 0.05 * f[i] for i in range(3)))
    # screen top/bottom of the actual frame -> world z on this plane
    z_bot = view.behind(0.5, 1.0, depth)[2]
    z_top = view.behind(0.5, 0.0, depth)[2]
    m = M("_sky", z0=round(z_bot, 2), z1=round(z_top, 2),
          stops=((0.0, hor), (0.55, hor), (0.80, midc), (1.0, top)))
    g = Geo()
    g._add(pts, [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)], m)
    ob = make_object("sky_backdrop", g)
    ray_only_camera(ob)
    return ob


def skyline(rnd, view, band=(0.06, 0.11), depth=95.0, cfg=None, bottom=0.80, gap_p=0.25, width=(0.05, 0.13)):
    """far city as a painted silhouette (v3b): flat camera-only blocks on a plane `depth` metres behind the target,
    tops inside the screen band (from the top), bottoms hidden behind the front row. Nothing 3D is placed behind
    the set, so ground, grass and far blocks can never rise above the front roofline."""
    cfg = cfg or {}
    col = tuple(cfg.get("skyline_rgb", PAL["teal"]))
    m = M("_flat", rgb=col, strength=cfg.get("skyline_strength", 0.82))
    g = Geo()
    f = view.f
    sx = -0.05
    n = 0
    while sx < 1.05:
        w = rnd.uniform(*width)
        if rnd.random() >= gap_p:
            top = rnd.uniform(*band)
            pts = []
            for dz in (-0.05, 0.05):
                for a, b in ((sx, bottom), (sx + w, bottom), (sx + w, top), (sx, top)):
                    p = view.behind(a, b, depth)
                    pts.append(tuple(p[i] + dz * f[i] for i in range(3)))
            g._add(pts, [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)], m)
            n += 1
        sx += w
    ob = make_object("skyline", g)
    ray_only_camera(ob)
    LOG.append(f"[rb] skyline {n} blocks, tops {band[0]:.2f}..{band[1]:.2f} of frame height")
    return ob


def clouds(rnd, view, count=4, cfg=None, band=(0.01, 0.07), depth_y=42.0):
    """3-5 low-poly clouds (3-5 flattened ico blobs each) placed in the top screen band, BEHIND the far skyline
    (depth_y = ground-plane y of the cloud), so they never cover buildings. Do not cast shadows."""
    cfg = cfg or {}
    white = M("matte", rgb=tuple(cfg.get("cloud_rgb", PAL["light"])), rough=0.95)
    out = []
    xs = [0.12 + (0.76 * (i + 0.5) / count) + rnd.uniform(-0.06, 0.06) for i in range(count)]
    for i, sx in enumerate(xs):
        sy = rnd.uniform(*band)
        # point on the view ray through (sx, sy) whose ground-plane y is depth_y
        p0 = view.behind(sx, sy, 0.0)
        s = (depth_y - p0[1]) / view.f[1]
        p = tuple(p0[j] + s * view.f[j] for j in range(3))
        g = Geo()
        sc = view.scale if view.ortho else view.dist * (36.0 / view.lens)
        size = rnd.uniform(1.6, 2.4) * sc / 28.0
        for b in range(rnd.randint(3, 5)):
            g.ico((rnd.uniform(-1.6, 1.6) * size, rnd.uniform(-0.4, 0.4) * size, rnd.uniform(-0.15, 0.35) * size),
                  size * rnd.uniform(0.7, 1.05), white, sub=1, scale=(1.4, 1.0, 0.55), rot=(0, 0, rnd.uniform(0, 40)))
        ob = make_object(f"cloud_{i}", g, p, (0, 0, view.az))
        no_shadow(ob)
        out.append(ob)
    return out


# =============================================================== 4. camera, light, keys
def camera(name="cam", lens=50.0, target=(0, 0, 1), preset="ORTHO35", ortho_scale=14.5, clip=(0.1, 200.0)):
    """ORTHO35: orthographic, framing by ortho_scale only (lens ignored). PERSP24: perspective 50 mm."""
    cd = bpy.data.cameras.new(name)
    if preset.upper().startswith("ORTHO"):
        cd.type = "ORTHO"
        cd.ortho_scale = ortho_scale
    else:
        cd.type = "PERSP"
        cd.lens = lens
    cd.sensor_fit = "AUTO"                       # portrait: ortho_scale = vertical world length
    cd.clip_start, cd.clip_end = clip
    co = bpy.data.objects.new(name, cd)
    link(co)
    tgt = empty(name + "_target", target)
    c = co.constraints.new("TRACK_TO")
    c.target = tgt
    c.track_axis = "TRACK_NEGATIVE_Z"
    c.up_axis = "UP_Y"
    bpy.context.scene.camera = co
    return co, tgt


def orbit_key(cam, tgt, frame, azimuth_deg, elev_deg, dist, target=None, scale=None):
    """key camera position on an orbit around target (and ortho_scale when given)."""
    if target is not None:
        tgt.location = target
        tgt.keyframe_insert("location", frame=frame)
    a, e = math.radians(azimuth_deg), math.radians(elev_deg)
    tx, ty, tz = tgt.location
    cam.location = (tx + dist * math.cos(e) * math.sin(a), ty - dist * math.cos(e) * math.cos(a), tz + dist * math.sin(e))
    cam.keyframe_insert("location", frame=frame)
    if scale is not None:
        cam.data.ortho_scale = scale
        cam.data.keyframe_insert("ortho_scale", frame=frame)


def frame_ortho(cam_cfg, framing, anchor, block="front"):
    """master §8-2: solve ortho_scale and target_z from the generated front row so that buildings fill
    framing.building_pct and the band above them is framing.sky_pct. If camera.ortho_scale is a number and
    camera.fit is false, that number is used as is. Sets VIEW and logs the result."""
    global VIEW
    az, el = cam_cfg.get("azimuth", 40), cam_cfg.get("elev", 35)
    bp = framing.get("building_pct", (55, 70))
    sp = framing.get("sky_pct", (15, 18))
    b_goal = framing.get("building_goal", (bp[0] + bp[1]) / 200.0)
    s_goal = framing.get("sky_goal", (sp[0] + sp[1]) / 200.0)
    preset = framing.get("preset", "master")
    gcols, grule = None, "mean"
    if preset == "road_caption":            # facade foot above the caption top on every caption column
        b_goal = framing.get("ground_goal", 0.495) - s_goal
        gcols, grule = tuple(framing.get("ground_cols", (0.2, 0.5, 0.8))), "max"
    feet = LAYOUT["blocks"].get(block, [])
    if cam_cfg.get("fit", True) or not isinstance(cam_cfg.get("ortho_scale"), (int, float)):
        S, tgt = fit_ortho(az, el, feet, b_goal, s_goal, anchor, cols=tuple(framing.get("fit_cols", (0.1, 0.3, 0.5, 0.7, 0.9))),
                           ground_cols=gcols, ground_rule=grule)
    else:
        S = float(cam_cfg["ortho_scale"])
        t = cam_cfg.get("target", (anchor[0], anchor[1], 4.0))
        tgt = (t[0], t[1], t[2])
    VIEW = View(az, el, tgt, S)
    LOG.append(f"[rb] framing preset={preset} ORTHO az={az} el={el} ortho_scale={S:.2f} target=({tgt[0]:.2f},{tgt[1]:.2f},{tgt[2]:.2f}) "
               f"goal building={b_goal:.2f} sky={s_goal:.2f} (H x0.45 rule would give target_z="
               f"{0.45 * (max(f[5] for f in feet) if feet else 0):.2f})")
    return S, tgt


def sun(energy=3.5, angle_deg=10.0, rot_deg=None, color=None, alt_deg=None, az_deg=None, kelvin_k=None):
    """sun light. Either rot_deg (Blender euler) or alt_deg/az_deg (altitude above horizon, azimuth in the same
    convention as the camera: az=0 sun sits at -Y). euler = (90-alt, 0, az)."""
    ld = bpy.data.lights.new("sun", "SUN")
    ld.energy = energy
    ld.angle = math.radians(angle_deg)
    col = color or (kelvin(kelvin_k) if kelvin_k else (255, 244, 228))
    ld.color = lin(col)[:3]
    lo = bpy.data.objects.new("sun", ld)
    link(lo)
    if rot_deg is None:
        rot_deg = (90 - (alt_deg if alt_deg is not None else 52), 0, az_deg if az_deg is not None else -25)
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


def world(rgb=(198, 205, 212), strength=0.75):
    """plain world colour: lights the scene (environment). The visible sky is sky_backdrop()."""
    w = bpy.context.scene.world or bpy.data.worlds.new("world")
    bpy.context.scene.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes.get("Background")
    bg.inputs[0].default_value = lin(rgb)
    bg.inputs[1].default_value = strength


def _rec(ob, frame, i, val):
    d = ANIM.setdefault(ob.name, {}).setdefault(frame, [None, None, None])
    if isinstance(d, tuple):
        d = list(d)
        ANIM[ob.name][frame] = d
    d[i] = tuple(val) if not isinstance(val, (int, float)) else (val, val, val)


def key_loc(ob, frame, loc):
    ob.location = loc
    ob.keyframe_insert("location", frame=frame)
    _rec(ob, frame, 0, loc)


def key_scale(ob, frame, s):
    ob.scale = (s, s, s) if isinstance(s, (int, float)) else s
    ob.keyframe_insert("scale", frame=frame)
    _rec(ob, frame, 2, s)


def key_rot(ob, frame, rot_deg):
    ob.rotation_euler = tuple(math.radians(r) for r in rot_deg)
    ob.keyframe_insert("rotation_euler", frame=frame)
    _rec(ob, frame, 1, rot_deg)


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
    s.cycles.transparent_max_bounces = 4          # contact-shadow discs are the only alpha surfaces
    s.cycles.caustics_reflective = False
    s.cycles.caustics_refractive = False
    s.render.use_motion_blur = False              # §9-5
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


# =============================================================== landmark: Gwanghwamun (0단계 C안)
def gwanghwamun(rnd, name, x, y, z=0.0, w=34.0, h=15.0, walls=22.0):
    """Gwanghwamun silhouette for the far end of the boulevard (proc, boxes only, ~1.4k tris).
    월대(돌기단) + 무지개문 3개가 뚫린 석축 + 주칠 2층 문루 + 2단 팔작지붕(처마 끝 들림) + 좌우 담장.
    Origin = front-centre at ground; the front faces -Y (camera side). Muted: granite, brick-red,
    slate roof, teal/ochre dancheong."""
    k = w / 34.0
    g = Geo()
    stone = M("concrete", rgb=mix(PAL["light"], PAL["shadow"], 0.26))
    stone_d = M("concrete", rgb=mix(PAL["light"], PAL["shadow"], 0.44))
    wallc = M("brick", rgb=mix(PAL["brick"], PAL["shadow"], 0.30))
    roofm = M("matte", rgb=mix(PAL["shadow"], PAL["teal"], 0.30), rough=0.85)
    roofd = M("matte", rgb=mix(PAL["shadow"], PAL["teal"], 0.10), rough=0.85)
    dancheong = M("matte", rgb=mix(PAL["teal"], PAL["light"], 0.22), rough=0.7)
    ochre = M("matte", rgb=mix(PAL["accent"], PAL["shadow"], 0.28), rough=0.75)
    dark = M("glass", tone="dark", lit=0)
    D = 15.0 * k                                    # 기단 깊이
    base_h = 2.2 * k
    g.cbox((0, D / 2, base_h / 2), (w + 4.0 * k, D, base_h), 0.10 * k, stone_d)
    g.cbox((0, D / 2, base_h + 0.35 * k), (w + 1.6 * k, D - 1.4 * k, 0.7 * k), 0.08 * k, stone)
    zf = base_h + 0.7 * k
    bh = 6.4 * k                                    # 석축(무지개문) 높이
    g.cbox((0, D / 2, zf + bh / 2), (w * 0.96, D - 2.6 * k, bh), 0.12 * k, stone)
    front_y = D / 2 - (D - 2.6 * k) / 2             # 석축 앞면
    for i in (-1, 0, 1):                            # 무지개문 3개: 앞면에 바로 붙인 어두운 반개구부
        aw = (6.0 if i == 0 else 4.8) * k
        ah = (bh - 0.9 * k) if i == 0 else (bh - 1.9 * k)
        ax = i * w * 0.275
        g.box((ax, front_y - 0.10 * k, zf + ah / 2 + 0.1 * k), (aw + 1.2 * k, 0.30 * k, ah + 0.7 * k), stone_d)
        g.box((ax, front_y - 0.26 * k, zf + ah / 2 + 0.1 * k), (aw, 0.18 * k, ah), dark)
    z1 = zf + bh
    g.box((0, D / 2, z1 + 0.30 * k), (w * 1.12, D + 1.6 * k, 0.62 * k), roofd)     # 1층 처마
    g.box((0, D / 2, z1 + 0.80 * k), (w * 1.05, D - 0.6 * k, 0.38 * k), roofm)
    t2h = 4.0 * k                                   # 2층 문루
    g.cbox((0, D / 2 + 0.5 * k, z1 + 0.99 * k + t2h / 2), (w * 0.78, D - 5.0 * k, t2h), 0.10 * k, wallc)
    g.box((0, D / 2 - 2.5 * k, z1 + 0.99 * k + t2h * 0.70), (w * 0.785, 0.26 * k, 0.85 * k), dancheong)
    g.box((0, D / 2 - 2.55 * k, z1 + 0.99 * k + t2h * 0.36), (w * 0.21, 0.30 * k, 1.3 * k), ochre)      # 현판
    z2 = z1 + 0.99 * k + t2h
    tiers = ((1.16, 1.30, 0.62), (1.06, 1.02, 0.62), (0.94, 0.62, 0.55), (0.62, 0.30, 0.55))
    for j, (sw, sd, sh) in enumerate(tiers):        # 2단 지붕 = 점점 좁아지는 널판 4장
        g.cbox((0, D / 2, z2 + (0.31 + j * 0.58) * k), (w * sw, D * sd, sh * k), 0.07 * k,
               roofm if j < 3 else roofd)
    for j, (sw, sd, sh) in enumerate(tiers[:2]):    # 처마 끝 들림: 단마다 좌우 끝을 위로 꺾은 판
        zt = z2 + (0.31 + j * 0.58) * k
        for sx in (-1, 1):
            g.box((sx * w * sw * 0.52, D / 2, zt + 0.16 * k), (w * 0.16, D * sd * 1.06, sh * k * 0.75),
                  roofd, rot=(0, 16.0 * sx, 0))
    g.box((0, D / 2, z2 + 2.42 * k), (w * 0.30, D * 0.16, 0.48 * k), roofd)        # 용마루
    for sx in (-1, 1):                              # 담장
        g.box((sx * (w / 2 + walls / 2 + 1.2 * k), D / 2, 1.05 * k), (walls, 1.5 * k, 2.1 * k), stone)
        g.box((sx * (w / 2 + walls / 2 + 1.2 * k), D / 2, 2.28 * k), (walls + 0.4 * k, 1.9 * k, 0.34 * k), roofd)
    ob = make_object(name, g, (x, y, z))
    LOG.append(f"[rb] gwanghwamun w={w:.1f} arch {zf:.1f}..{z1:.1f} hall {z1:.1f}..{z2:.1f} roof top {z2 + 2.7 * k:.1f}")
    return ob, z2 + 2.7 * k


# =============================================================== ground / distance
def ground_plane(name, x0, x1, y0, y1, rgb=None, z=0.0, scale=1.5):
    """one big flat slab (far ground for a perspective cut): the set's own ground ends, so the frame
    needs a plane that runs to the horizon."""
    g = Geo()
    m = M("paving", rgb=tuple(rgb or PAL["concrete"]), scale=scale)
    g.box(((x0 + x1) / 2, (y0 + y1) / 2, z - 0.05), (x1 - x0, y1 - y0, 0.1), m)
    return make_object(name, g)


def mist_pass(start=60.0, depth=220.0, rgb=(222, 228, 228), strength=0.9, falloff="QUADRATIC"):
    """World mist as a render PASS mixed in the compositor (master §4-1: a pass, not a Volume material).
    Best effort: any API mismatch logs a warning and leaves the render untouched."""
    try:
        sc = bpy.context.scene
        w = sc.world
        w.mist_settings.start = float(start)
        w.mist_settings.depth = float(depth)
        w.mist_settings.falloff = falloff
        for vl in sc.view_layers:
            vl.use_pass_mist = True
        sc.use_nodes = True
        nt = sc.node_tree
        nt.nodes.clear()
        rl = nt.nodes.new("CompositorNodeRLayers")
        mul = nt.nodes.new("CompositorNodeMath")
        mul.operation = "MULTIPLY"
        mul.inputs[1].default_value = float(strength)
        rgbn = nt.nodes.new("CompositorNodeRGB")
        rgbn.outputs[0].default_value = lin(rgb)
        mixn = nt.nodes.new("CompositorNodeMixRGB")
        mixn.blend_type = "MIX"
        comp = nt.nodes.new("CompositorNodeComposite")
        nt.links.new(rl.outputs["Mist"], mul.inputs[0])
        nt.links.new(mul.outputs[0], mixn.inputs[0])
        nt.links.new(rl.outputs["Image"], mixn.inputs[1])
        nt.links.new(rgbn.outputs[0], mixn.inputs[2])
        nt.links.new(mixn.outputs[0], comp.inputs[0])
        LOG.append(f"[rb] mist pass start={start:.0f} depth={depth:.0f} strength={strength} colour={tuple(rgb)}")
        return True
    except Exception as e:                       # never let fog stop a cut
        LOG.append(f"[rb] WARNING mist disabled ({type(e).__name__}: {e})")
        return False
