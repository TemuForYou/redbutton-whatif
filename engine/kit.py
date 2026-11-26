"""Blender scene kit (runs INSIDE Blender 4.2 LTS python). Flat-shaded low-poly helpers."""
import math
import bpy
import bmesh
from mathutils import Vector

_MATS = {}


def srgb_to_lin(c):
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def lin(rgb):
    return tuple(srgb_to_lin(v) for v in rgb) + (1.0,)


def reset():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for blocks in (bpy.data.meshes, bpy.data.materials, bpy.data.cameras, bpy.data.lights):
        for b in list(blocks):
            blocks.remove(b)
    _MATS.clear()


def mat(name, rgb, rough=0.65, emis=None, emis_strength=0.0):
    """rgb in sRGB 0-255. Cached by name."""
    if name in _MATS:
        return _MATS[name]
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = lin(rgb)
    b.inputs["Roughness"].default_value = rough
    if emis is not None:
        b.inputs["Emission Color"].default_value = lin(emis)
        b.inputs["Emission Strength"].default_value = emis_strength
    _MATS[name] = m
    return m


def _obj_from_bm(name, bm, material, loc):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = False          # flat shading = low-poly look
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    if material is not None:
        me.materials.append(material)
    ob.location = loc
    return ob


def box(name, size, loc=(0, 0, 0), material=None):
    """size=(x,y,z) meters. Blender is Z-up."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= size[0]
        v.co.y *= size[1]
        v.co.z *= size[2]
    return _obj_from_bm(name, bm, material, loc)


def ico(name, radius, loc=(0, 0, 0), material=None, sub=1):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=sub, radius=radius)
    return _obj_from_bm(name, bm, material, loc)


def empty(name, loc=(0, 0, 0)):
    e = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(e)
    e.location = loc
    return e


def camera(name="cam", lens=28.0, target=(0, 0, 1)):
    cd = bpy.data.cameras.new(name)
    cd.lens = lens
    cd.clip_start = 0.05
    cd.clip_end = 2000
    co = bpy.data.objects.new(name, cd)
    bpy.context.scene.collection.objects.link(co)
    tgt = empty(name + "_target", target)
    c = co.constraints.new("TRACK_TO")
    c.target = tgt
    c.track_axis = "TRACK_NEGATIVE_Z"
    c.up_axis = "UP_Y"
    bpy.context.scene.camera = co
    return co, tgt


def orbit_key(cam, tgt, frame, azimuth_deg, elev_deg, dist, target=None):
    """place camera on a sphere around target and keyframe it."""
    if target is not None:
        tgt.location = target
        tgt.keyframe_insert("location", frame=frame)
    a, e = math.radians(azimuth_deg), math.radians(elev_deg)
    t = Vector(tgt.location)
    cam.location = t + Vector((dist * math.cos(e) * math.sin(a), -dist * math.cos(e) * math.cos(a), dist * math.sin(e)))
    cam.keyframe_insert("location", frame=frame)


def sun(energy=3.5, angle_deg=6.0, rot_deg=(50, 0, 35), color=(255, 244, 228)):
    ld = bpy.data.lights.new("sun", "SUN")
    ld.energy = energy
    ld.angle = math.radians(angle_deg)      # soft shadow edge
    ld.color = lin(color)[:3]
    lo = bpy.data.objects.new("sun", ld)
    bpy.context.scene.collection.objects.link(lo)
    lo.rotation_euler = tuple(math.radians(r) for r in rot_deg)
    return lo


def point(name, loc, energy=200, color=(255, 200, 140), radius=0.2):
    ld = bpy.data.lights.new(name, "POINT")
    ld.energy = energy
    ld.color = lin(color)[:3]
    ld.shadow_soft_size = radius
    lo = bpy.data.objects.new(name, ld)
    bpy.context.scene.collection.objects.link(lo)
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


def creature(name, height, loc, body_rgb=(30, 30, 36)):
    """빨간 버튼 시리즈 공용 물음표 생명체: 검은 다면체 + 다리 2 + 흰 물음표 블록.
    Returns the root empty; move/scale the root."""
    root = empty(name, loc)
    h = height
    bm_ = mat("creature_body", body_rgb, rough=0.55)
    wm = mat("creature_block", (242, 242, 236), rough=0.4)
    leg = mat("creature_leg", (24, 24, 28), rough=0.6)
    parts = [
        ico(name + "_body", 0.42 * h, (0, 0, 0.56 * h), bm_, sub=1),
        box(name + "_legL", (0.13 * h, 0.13 * h, 0.2 * h), (-0.16 * h, 0, 0.1 * h), leg),
        box(name + "_legR", (0.13 * h, 0.13 * h, 0.2 * h), (0.16 * h, 0, 0.1 * h), leg),
        box(name + "_block", (0.22 * h, 0.12 * h, 0.22 * h), (0, 0, 1.12 * h), wm),
    ]
    for p in parts:
        p.parent = root
    return root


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
