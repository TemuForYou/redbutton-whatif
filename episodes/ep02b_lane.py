"""ep02b_lane: 0단계 B안 — PERSP24 + fit_persp (카메라 변수만).

ep01_hudtest 와 같은 세트(3층 이하 낮은 앞줄 = "가운데 비우고 가장자리 낮추기")에 **원근 카메라**만 바꿔
같은 5초 컷을 만든다. 다른 점은 원근 카메라가 요구하는 두 가지뿐이다.
  1) 앞쪽 광장: 원근 + 지평선 0.30~0.55 에서는 화면 아래가 곧 카메라 발밑이라, 세트 앞 가장자리를
     `framing.set_front_y`(기본 -18)까지 늘여 군중이 설 바닥을 만든다(ORTHO ep01 은 y=0.5 에서 시작).
  2) 수평선에 붙인 원경: ep01 의 skyline 은 화면 위 0.06~0.11 에 그려진 painted 판이다. 원근에서는
     원경 건물이 지평선에 붙어야 하므로 skyline 을 horizon_y 기준으로 다시 놓고, 지평선까지 이어지는
     먼 바닥(`ground_plane`)을 깐다.

카메라: preset PERSP24 (lens = json `camera.lens`, 기본 50), az 40, **pitch = geo.persp_pitch(horizon_y)**,
카메라 높이 2.2 m, 거리는 `camera.dist` 또는 `framing.persp.target_sy` 로 푼다. 높이/피치/거리를 한 번에
풀면 변수가 둘이 되므로, 여기서는 **0.30 과 0.55 두 점이 카메라 위치/높이/거리를 공유하고 pitch 만 다르다.**
"""
import math
import random

from engine import geo as G


def build(K, spec):
    seed = spec.get("seed", 7)
    R = lambda k: random.Random(seed * 1000 + k)
    look = spec.get("look", {})
    K.set_look(look)
    cam_cfg = spec.get("camera", {})
    fr = spec.get("framing", {})
    pc = fr.get("persp", {})
    city = dict(spec.get("city", {}))
    city["windows"] = spec.get("windows", {})
    front_y = fr.get("front_row_y", 12.0)
    city["front_y"] = front_y
    az = cam_cfg.get("azimuth", 40)
    city["side"] = 1 if az >= 0 else -1
    ax, ay = fr.get("event_anchor", (0.0, front_y))
    lens = cam_cfg.get("lens", 50.0)
    horizon_y = pc.get("horizon_y", 0.30)
    cam_z = pc.get("cam_z", 2.2)

    # ---------------------------------------------------------------- 1 light
    K.world(tuple(city.get("sky_rgb", (198, 205, 212))), city.get("sky_strength", K.LOOK["_world"]))
    K.sun(energy=city.get("sun_energy", K.LOOK["_sun"]), angle_deg=city.get("sun_angle_deg", 10),
          alt_deg=city.get("sun_alt_deg", K.LOOK["_alt"]), az_deg=city.get("sun_az_deg", -25),
          kelvin_k=K.LOOK["_kelvin"])

    # ---------------------------------------------------------------- 2 set: low front row, open sky band
    lo, hi = fr.get("front_row_floors", (2, 3))
    X0, X1 = fr.get("set_x", (-32.0, 32.0))
    K.city_block(R(2), X0, X1, front_y, city, depth=tuple(fr.get("front_row_depth", (7, 10))),
                 floors=(lo, hi), prefix="front", accent_x=ax)
    feet = K.LAYOUT["blocks"]["front"]

    # ---------------------------------------------------------------- 3 camera solve (PERSP)
    dist_cfg = pc.get("dist")
    target_sy = pc.get("target_sy")
    d, tgt, V, info = G.fit_persp(az, horizon_y, feet, anchor=(ax, ay), aspect=1080 / 1920, lens=lens,
                                 cam_z=cam_z, dist=dist_cfg, target_sy=target_sy,
                                 goal=pc.get("goal", "top"), cols=tuple(fr.get("fit_cols", (0.1, 0.3, 0.5, 0.7, 0.9))))
    K.VIEW = V
    K.LOG.append(f"[rb] PERSP24 lens={lens} az={az} pitch={info['pitch']:.2f} deg cam_z={cam_z} dist={d:.2f} "
                 f"target=({tgt[0]:.2f},{tgt[1]:.2f},{tgt[2]:.2f}) horizon_y={horizon_y} "
                 f"row top={info['row_top']} feet={info['row_feet']} (target_sy={target_sy})")
    K.LOG.append(f"[rb] PERSP hFOV={2 * math.degrees(math.atan(0.5 * 36.0 / lens * 1080 / 1920)):.1f} deg "
                 f"vFOV={2 * math.degrees(math.atan(18.0 / lens)):.1f} deg")

    # ---------------------------------------------------------------- 4 ground that reaches the horizon
    Y0 = fr.get("set_front_y", -18.0)
    Y1 = max(f[3] for f in feet) + fr.get("ground_back_margin", 0.5)
    city["set_x"], city["ground_y"] = (X0, X1), (Y0, Y1)
    st = K.street(R(1), city)
    z_side = st["side_z"]
    K.plinth(R(8), X0, X1, Y0, Y1, city.get("plinth_depth", 0.2), faces=("-y", "+x" if az > 0 else "-x"))
    far = fr.get("far_ground", {})
    if far.get("enabled", True):
        K.ground_plane("far_ground", -320, 320, Y0 - 20, Y0 + far.get("reach", 420), rgb=far.get("rgb"),
                       z=far.get("z", -0.13), scale=far.get("scale", 2.2))
    K.LOG.append(f"[rb] set x {X0:.1f}..{X1:.1f} y {Y0:.1f}..{Y1:.1f} (perspective foreground + plaza)")

    def ground_at(y):
        return 0.0 if st["y_far"] + 0.3 < y < st["y_near"] - 0.3 else z_side

    # ---------------------------------------------------------------- 5 sky / far city on the horizon
    K.sky_backdrop(V, look)
    sm = fr.get("skyline", {})
    K.skyline(R(3), V, (horizon_y - sm.get("band", 0.12), horizon_y - sm.get("band", 0.12) * 0.25),
              depth=sm.get("depth", 140.0), cfg=look, bottom=horizon_y + sm.get("under", 0.02),
              gap_p=sm.get("gap_p", 0.22), width=tuple(sm.get("width", (0.05, 0.13))))
    K.clouds(R(7), V, look.get("clouds", 4), look, band=(max(0.01, horizon_y - 0.44), max(0.04, horizon_y - 0.36)),
             depth_y=Y1 + 180.0)

    # ---------------------------------------------------------------- 6 props + crowd (12, foreground plaza)
    keep = []
    K.props(R(4), (X0 + 1, X1 - 1, st["y_near"], front_y - 0.3), keep, city, curb_y=st["y_near"] + 0.55, face=-1)
    cap = spec.get("caption", {})
    band = cap.get("band", [970, 1245])
    cap_box = ((540 - cap.get("max_width", 793) / 2) / 1080, band[0] / 1920,
               (540 + cap.get("max_width", 793) / 2) / 1080, band[1] / 1920)
    crowd_cfg = dict(spec.get("crowd", {}))
    if crowd_cfg.get("count", 0):
        K.crowd(R(6), "crowd", crowd_cfg["count"], crowd_cfg, keep_out=list(keep), view=V,
                face_to=(ax, front_y), avoid_screen=[cap_box] if crowd_cfg.get("avoid_caption", True) else [],
                z=z_side, z_fn=ground_at,
                instance=bool(crowd_cfg.get("instance", False)))

    # ---------------------------------------------------------------- 7 camera: one key, no motion
    cam, tg = K.camera(preset="PERSP24", lens=lens, target=tgt, clip=tuple(cam_cfg.get("clip", (0.1, 400))))
    K.orbit_key(cam, tg, 1, az, info["pitch"], d, target=tgt)
    K.LOG.append(f"[rb] camera PERSP STATIC: single key at frame 1 (az={az} pitch={info['pitch']:.2f} dist={d:.2f})")
