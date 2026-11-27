"""ep00_test v3: 12 falling objects on a real street, then the ? creature rises. 8.2 s render test.
Worked example of 마스터 지시문 v2 §4 order:  light -> set -> (camera solve) -> event layout -> motion -> camera keys.

Everything timed comes from the json (lines, motion.fall, motion.creature, hud). Positions of the event are NOT
random: they are solved from screen anchors (json fall.screen_x / land_y, motion.creature.screen_x / top_sy) after
the ORTHO35 framing is fixed, so they stay on screen and out of the caption box for any seed.
Sub-seeds (master §4-3): 1 street, 2 front row, 3 far row, 4 props, 5 falls, 6 crowd, 7 clouds.
Blender Z-up, metres, 30 fps.
"""
import random


def smooth(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def build(K, spec):
    fps = spec.get("fps", 30)
    n_frames = int(round(spec["duration"] * fps))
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
    city["side"] = 1 if cam_cfg.get("azimuth", 40) >= 0 else -1
    motion = spec.get("motion", {})
    mf = motion.get("fall", {})
    mc = motion.get("creature", spec.get("creature", {}))
    fall = spec.get("fall", {})
    ax, ay = fr.get("event_anchor", (0.0, 8.0))

    # ---------------------------------------------------------------- 1 light
    K.world(tuple(city.get("sky_rgb", (198, 205, 212))), city.get("sky_strength", K.LOOK["_world"]))
    K.sun(energy=city.get("sun_energy", K.LOOK["_sun"]), angle_deg=city.get("sun_angle_deg", 10),
          alt_deg=city.get("sun_alt_deg", K.LOOK["_alt"]), az_deg=city.get("sun_az_deg", -25),
          kelvin_k=K.LOOK["_kelvin"])

    # ---------------------------------------------------------------- 2 set (finite diorama, master §2-4)
    import math
    az = cam_cfg.get("azimuth", 40)
    xc = ax - (front_y - ay) * math.tan(math.radians(az))      # where the centre column meets the front row
    accent_x = xc                                               # shop behind the event gets the accent awning
    per_floor = 3.0 * math.cos(math.radians(cam_cfg.get("elev", 35)))
    slope = abs(math.sin(math.radians(az))) * math.sin(math.radians(cam_cfg.get("elev", 35)))
    lo, hi = fr.get("front_row_floors", (2, 5))

    def floors_fn(x):            # buildings on the high side of the 40 deg diagonal lose floors (keeps the sky band)
        drop = max(0.0, (xc - x) if az > 0 else (x - xc)) * slope / per_floor
        return lo, max(lo, min(hi, int(math.floor(hi - drop))))

    K.city_block(R(2), -46, 46, front_y, city, depth=tuple(fr.get("front_row_depth", (7, 10))),
                 prefix="front", accent_x=accent_x, floors_fn=floors_fn)

    # camera framing is solved here (math only); the camera object is keyed last
    S, tgt = K.frame_ortho(cam_cfg, fr, (ax, ay))
    V = K.VIEW
    feet = K.trim_block("front", V.x_at(0.0, front_y) - 9.5, V.x_at(1.0, front_y) + 9.5)
    X0, X1 = min(f[0] for f in feet) - 0.4, max(f[1] for f in feet) + 0.4
    back = max(f[3] for f in feet)
    Y0 = fr.get("set_front_y", 0.5)
    Y1 = back + fr.get("ground_back_margin", 0.5)        # v3b: ground ends right behind the front row
    city["set_x"], city["ground_y"] = (X0, X1), (Y0, Y1)
    st = K.street(R(1), city)
    z_side = st["side_z"]
    K.plinth(R(8), X0, X1, Y0, Y1, city.get("plinth_depth", 0.2), faces=("-y", "+x" if az > 0 else "-x"))
    K.LOG.append(f"[rb] set x {X0:.1f}..{X1:.1f} y {Y0:.1f}..{Y1:.1f} (finite diorama)")

    def ground_at(y):                                   # road top is z=0, sidewalks are z_side
        return 0.0 if st["y_far"] + 0.3 < y < st["y_near"] - 0.3 else z_side

    K.sky_backdrop(V, look)
    K.skyline(R(3), V, tuple(fr.get("far_top_sy", (0.06, 0.11))), cfg=look, gap_p=fr.get("far_gap_p", 0.25))
    K.clouds(R(7), V, look.get("clouds", 4), look, depth_y=Y1 + 30.0)

    # ---------------------------------------------------------------- 3 event layout (screen anchored)
    h = mc.get("height", 5.0)
    cy = mc.get("y", 9.7)
    cx = V.x_at(mc.get("screen_x", 0.58), cy)
    ex = K.creature_extent(h)
    top_goal = mc.get("top_sy", 0.665)
    for _ in range(40):                       # keep the creature fully under the caption box
        gz = ground_at(cy)
        top = K.box_extent(V, cx + ex[0], cx + ex[1], cy + ex[2], cy + ex[3], gz, gz + ex[5])[1]
        if top >= top_goal or cy < 5.0:
            break
        cy -= 0.1
        cx = V.x_at(mc.get("screen_x", 0.58), cy)
    K.LOG.append(f"[rb] creature at ({cx:.2f},{cy:.2f}) top_sy={top:.3f}")
    cre_area = (cx + ex[0] - 0.3, cx + ex[1] + 0.3, cy + ex[2] - 0.3, cy + ex[3] + 0.3)

    rows = fall.get("land_y", (8.4, 9.4, 10.2))
    n = fall.get("count", 12)
    sx0, sx1 = fall.get("screen_x", (0.12, 0.88))
    per = fall.get("per_row", 7)
    while True:                               # add columns until every object has its own spot
        cand = []
        for ri, yy in enumerate(rows):
            for c in range(per):
                sx = sx0 + (sx1 - sx0) * (c + (0.5 if ri % 2 else 0.0)) / (per - 0.5)
                x = V.x_at(sx, yy)
                if cre_area[0] - 0.8 < x < cre_area[1] + 0.8 and yy < cre_area[3] + 0.8:
                    continue                  # never land inside the creature's footprint
                cand.append((x, yy))
        if len(cand) >= n or per >= 12:
            break
        per += 1
    if len(cand) < n:
        K.LOG.append(f"[rb] WARNING only {len(cand)} landing spots for {n} objects")
    step_i = len(cand) / float(n)
    spots = [cand[int(i * step_i)] for i in range(min(n, len(cand)))]
    rnd = R(5)
    rnd.shuffle(spots)
    xs = [p[0] for p in spots]
    ys = [p[1] for p in spots]
    fall_area = (min(xs) - 1.2, max(xs) + 1.2, min(ys) - 1.0, max(ys) + 1.0)

    # props: shop sidewalk (lamps on the curb), foreground left/right (master §8-1 전경 최소 2개)
    keep = [fall_area, cre_area]
    for ob_, foot, tris_, acc_ in K.LAYOUT.get("objs", {}).get("front", []):
        if acc_:                                         # keep the accent storefront visible (no trees/lamps in front)
            keep.append((foot[0] - 1.0, foot[1] + 1.0, st["y_near"] - 0.5, foot[2]))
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
    keep_fg = [(fl[0] - 0.9, fl[0] + 0.9, fl[1] - 0.6, fl[1] + 0.6), (frt[0] - 0.4, frt[0] + 1.5, frt[1] - 0.4, frt[1] + 0.6)]

    # crowd between camera and event; never behind the caption box
    cap = spec.get("caption", {})
    cap_box = ((540 - cap.get("max_width", 760) / 2) / 1080, cap.get("y", 970) / 1920,
               (540 + cap.get("max_width", 760) / 2) / 1080, cap.get("y_max", 1245) / 1920)
    crowd_cfg = spec.get("crowd", {})
    if crowd_cfg.get("count", 0):
        spot_boxes = [(x - 1.2, x + 1.2, y - 1.0, y + 1.0) for x, y in spots]
        K.crowd(R(6), "crowd", crowd_cfg["count"], crowd_cfg, keep_out=[k for k in keep if k is not fall_area] + spot_boxes + keep_fg, view=V,
                face_to=((fall_area[0] + fall_area[1]) / 2, (fall_area[2] + fall_area[3]) / 2),
                avoid_screen=[cap_box], z=z_side, z_fn=ground_at)

    # ---------------------------------------------------------------- 4 motion
    t0, step = mf.get("t_land0", 0.4), mf.get("t_land_step", 0.13)
    z_top = mf.get("h0", 12.0)
    mix = fall.get("mix", list(K.CRATE_KINDS))
    acc_i = fall.get("accent_index", 5)
    made = []
    for i in range(n):                                     # 1) shapes
        kind = mix[i % len(mix)] if fall.get("cycle", False) else rnd.choice(mix)
        ob, half, rad = K.crate(rnd, f"fall_{i:02d}_{kind}", kind, accent=(i == acc_i),
                                accent_full=(i == acc_i and fall.get("accent_full", False)))
        made.append((ob, half, rad, 1 + int(round((t0 + i * step) * fps))))
    # 2) spots: put as many objects as possible inside the check rows at the check frame (screen solved)
    chk = fall.get("check_frame", 40)
    band = fall.get("check_band_sy", (0.26, 0.47))
    mid = (band[0] + band[1]) / 2
    order = sorted(range(n), key=lambda i: -K.fall_bottom_at(chk, made[i][1], z_top, ground_at(rows[-1]), made[i][3], fps, mf))
    free = list(range(len(spots)))
    assign = {}
    for i in order:
        ob, half, rad, fl_ = made[i]
        best = None
        for j in free:
            x, y = spots[j]
            hb = K.fall_bottom_at(chk, half, z_top, ground_at(y), fl_, fps, mf)
            sy = V.project((x, y, ground_at(y) + hb + half))[1]
            if band[0] + 0.01 <= sy <= band[1] - 0.01 and V.project((x, y, ground_at(y)))[1] < 0.97:
                d = abs(sy - mid)
                if best is None or d < best[0]:
                    best = (d, j)
        if best:
            assign[i] = best[1]
            free.remove(best[1])
    rest = [j for j in free if V.project((spots[j][0], spots[j][1], 0.0))[1] < 0.97] + \
           [j for j in free if V.project((spots[j][0], spots[j][1], 0.0))[1] >= 0.97]
    rnd.shuffle(rest)
    for i in range(n):
        if i not in assign:
            assign[i] = rest.pop(0)
    in_band = 0
    for i in range(n):                                     # 3) motion
        ob, half, rad, f_land = made[i]
        x, y = spots[assign[i]]
        sh = K.contact_shadow(f"shadow_{i:02d}", rad) if mf.get("contact_shadow", True) else None
        K.animate_fall(ob, half, x, y, ground_at(y), z_top, f_land, fps, mf, rnd, sh, yaw=rnd.uniform(-25, 25))
        hb = K.fall_bottom_at(chk, half, z_top, ground_at(y), f_land, fps, mf)
        if band[0] <= V.project((x, y, ground_at(y) + hb + half))[1] <= band[1]:
            in_band += 1
    K.LOG.append(f"[rb] fall: {in_band}/{n} objects inside screen rows {band[0]:.2f}-{band[1]:.2f} at frame {chk}")

    r0, r1 = mc.get("rise_start", 4.8), mc.get("rise_end", 6.2)
    ov = mc.get("overshoot", 0.2)
    cz = ground_at(cy)
    cre = K.creature("cre", h, (cx, cy, -h - 1.0))
    f0, f1 = 1 + int(round(r0 * fps)), 1 + int(round(r1 * fps))
    f_ov = max(f0 + 1, f1 - int(round(ov * fps)))
    K.key_loc(cre, 1, (cx, cy, -h - 1.0))
    K.key_loc(cre, f0, (cx, cy, -h - 1.0))
    for f in range(f0 + 1, f_ov + 1):                    # ease-out rise to +4 % of height
        u = (f - f0) / max(1, f_ov - f0)
        e = 1 - (1 - u) ** 3
        K.key_loc(cre, f, (cx, cy, (-h - 1.0) * (1 - e) + (cz + 0.04 * h) * e))
    for f in range(f_ov + 1, f1 + 1):                    # 0.2 s overshoot settle
        u = (f - f_ov) / max(1, f1 - f_ov)
        K.key_loc(cre, f, (cx, cy, cz + 0.04 * h * (1 - smooth(u))))
    K.key_loc(cre, n_frames, (cx, cy, cz))

    # ---------------------------------------------------------------- 5 camera (keys every 3 frames)
    az0, el = cam_cfg.get("azimuth", 40), cam_cfg.get("elev", 35)
    orbit = cam_cfg.get("orbit_deg", 4)                  # total drift in this single cut (3-7 deg)
    push = cam_cfg.get("push_pct", 3) / 100.0
    reveal = cam_cfg.get("reveal_zoom_pct", -6) / 100.0     # >0 zoom in (§9-4-6), <0 pull back (§4-4)
    t_last = t0 + (n - 1) * step
    cam, tg = K.camera(preset=cam_cfg.get("preset", "ORTHO35"), ortho_scale=S, target=tgt,
                       clip=tuple(cam_cfg.get("clip", (0.1, 200))))
    frames = list(range(1, n_frames + 1, 3))
    if frames[-1] != n_frames:
        frames.append(n_frames)
    # zoom about the event, not the frame centre: the zoom point keeps its screen position (ortho is linear)
    p_fall = ((fall_area[0] + fall_area[1]) / 2, (fall_area[2] + fall_area[3]) / 2, ground_at(rows[0]) + 0.5)
    p_cre = (cx, cy, cz + 0.6 * h)
    for f in frames:
        t = (f - 1) / fps
        k_push = push * smooth(t / max(0.1, t_last)) - push * 0.7 * smooth((t - t_last) / 0.8)   # push in, pull back
        k_rev = reveal * smooth((t - r0 - 0.1) / 1.2)                                          # show the size
        k = 1.0 - k_push - k_rev
        tot = abs(k_push) + abs(k_rev)
        w = abs(k_rev) / tot if tot > 1e-6 else 0.0
        P = tuple(p_fall[i] * (1 - w) + p_cre[i] * w for i in range(3))
        tg_k = tuple(P[i] + (tgt[i] - P[i]) * k for i in range(3))
        az = az0 - orbit / 2 + orbit * t / spec["duration"]
        K.orbit_key(cam, tg, f, az, el, cam_cfg.get("dist", 80), target=tg_k, scale=S * k)
