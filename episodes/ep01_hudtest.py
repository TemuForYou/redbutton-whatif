"""ep01_hudtest: 5.0 s still cut that tests the reference overlay — 1-frame white flash, HUD (label 22 / value 65,
elapsed top-right) and a box-less serif subtitle. Static camera, no falling objects, no narration.
Same build order as ep00_test: light -> set -> camera solve -> props/crowd -> camera keys (one key = no motion).
"""
import math
import random


def build(K, spec):
    fps = spec.get("fps", 30)
    seed = spec.get("seed", 7)
    R = lambda k: random.Random(seed * 1000 + k)

    look = spec.get("look", {})
    K.set_look(look)
    cam_cfg = spec.get("camera", {})
    fr = spec.get("framing", {})
    city = dict(spec.get("city", {}))
    city["windows"] = spec.get("windows", {})
    front_y = fr.get("front_row_y", 12.0)
    city["front_y"] = front_y
    az = cam_cfg.get("azimuth", 40)
    el = cam_cfg.get("elev", 24)
    city["side"] = 1 if az >= 0 else -1
    ax, ay = fr.get("event_anchor", (0.0, 8.0))

    # ---------------------------------------------------------------- 1 light
    K.world(tuple(city.get("sky_rgb", (198, 205, 212))), city.get("sky_strength", K.LOOK["_world"]))
    K.sun(energy=city.get("sun_energy", K.LOOK["_sun"]), angle_deg=city.get("sun_angle_deg", 10),
          alt_deg=city.get("sun_alt_deg", K.LOOK["_alt"]), az_deg=city.get("sun_az_deg", -25),
          kelvin_k=K.LOOK["_kelvin"])

    # ---------------------------------------------------------------- 2 set (finite diorama)
    xc = ax - (front_y - ay) * math.tan(math.radians(az))      # where the centre column meets the front row
    accent_x = xc
    per_floor = 3.0 * math.cos(math.radians(el))
    slope = abs(math.sin(math.radians(az))) * math.sin(math.radians(el))
    lo, hi = fr.get("front_row_floors", (2, 5))

    def floors_fn(x):            # buildings on the high side of the diagonal lose floors (keeps the sky band)
        drop = max(0.0, (xc - x) if az > 0 else (x - xc)) * slope / per_floor
        return lo, max(lo, min(hi, int(math.floor(hi - drop))))

    K.city_block(R(2), -46, 46, front_y, city, depth=tuple(fr.get("front_row_depth", (7, 10))),
                 prefix="front", accent_x=accent_x, floors_fn=floors_fn)

    S, tgt = K.frame_ortho(cam_cfg, fr, (ax, ay))
    V = K.VIEW
    feet = K.trim_block("front", V.x_at(0.0, front_y) - 9.5, V.x_at(1.0, front_y) + 9.5)
    X0, X1 = min(f[0] for f in feet) - 0.4, max(f[1] for f in feet) + 0.4
    back = max(f[3] for f in feet)
    Y0 = fr.get("set_front_y", 0.5)
    Y1 = back + fr.get("ground_back_margin", 0.5)
    city["set_x"], city["ground_y"] = (X0, X1), (Y0, Y1)
    st = K.street(R(1), city)
    z_side = st["side_z"]
    K.plinth(R(8), X0, X1, Y0, Y1, city.get("plinth_depth", 0.2), faces=("-y", "+x" if az > 0 else "-x"))
    K.LOG.append(f"[rb] set x {X0:.1f}..{X1:.1f} y {Y0:.1f}..{Y1:.1f} (finite diorama)")

    def ground_at(y):           # road top is z=0, sidewalks are z_side
        return 0.0 if st["y_far"] + 0.3 < y < st["y_near"] - 0.3 else z_side

    K.sky_backdrop(V, look)
    K.skyline(R(3), V, tuple(fr.get("far_top_sy", (0.06, 0.11))), cfg=look, gap_p=fr.get("far_gap_p", 0.25))
    K.clouds(R(7), V, look.get("clouds", 4), look, depth_y=Y1 + 30.0)

    # ---------------------------------------------------------------- 3 props + crowd (no event this cut)
    keep = []
    K.props(R(4), (X0 + 1, X1 - 1, st["y_near"], front_y - 0.3), keep, city, curb_y=st["y_near"] + 0.55, face=-1)
    fl = V.ground(0.11, 0.955, 0.0)
    frt = V.ground(0.90, 0.95, 0.0)
    fl = (max(X0 + 1.0, fl[0]), max(Y0 + 0.8, fl[1]))
    frt = (min(X1 - 1.8, frt[0]), max(Y0 + 0.8, frt[1]))
    rp = R(4)
    K.planter(rp, "fg_planter", fl[0], fl[1], ground_at(fl[1]))
    K.bollard(rp, "fg_bollard_0", frt[0], frt[1], ground_at(frt[1]))
    K.bollard(rp, "fg_bollard_1", frt[0] + 1.1, frt[1] + 0.2, ground_at(frt[1]))
    K.LOG.append(f"[rb] foreground props at ({fl[0]:.1f},{fl[1]:.1f}) and ({frt[0]:.1f},{frt[1]:.1f})")
    keep_fg = [(fl[0] - 0.9, fl[0] + 0.9, fl[1] - 0.6, fl[1] + 0.6),
               (frt[0] - 0.4, frt[0] + 1.5, frt[1] - 0.4, frt[1] + 0.6)]

    cap = spec.get("caption", {})
    band = cap.get("band", [cap.get("y", 970), cap.get("y_max", 1245)])
    cap_box = ((540 - cap.get("max_width", 793) / 2) / 1080, band[0] / 1920,
               (540 + cap.get("max_width", 793) / 2) / 1080, band[1] / 1920)
    crowd_cfg = spec.get("crowd", {})
    if crowd_cfg.get("count", 0):
        K.crowd(R(6), "crowd", crowd_cfg["count"], crowd_cfg, keep_out=list(keep) + keep_fg, view=V,
                face_to=(xc, front_y), avoid_screen=[cap_box], z=z_side, z_fn=ground_at)

    # ---------------------------------------------------------------- 4 camera: ONE key = no motion at all
    cam, tg = K.camera(preset=cam_cfg.get("preset", "ORTHO35"), ortho_scale=S, target=tgt,
                       clip=tuple(cam_cfg.get("clip", (0.1, 200))))
    K.orbit_key(cam, tg, 1, az, el, cam_cfg.get("dist", 80), target=tgt, scale=S)
    K.LOG.append(f"[rb] camera STATIC: single key at frame 1, az={az} el={el} ortho_scale={S:.2f}")
