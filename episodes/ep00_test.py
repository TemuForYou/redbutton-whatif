"""ep00_test v2: 실제 거리 위에 낙하물 12개가 떨어지고, 물음표 생명체가 솟는 8.2초 테스트.
템플릿(docs/TEMPLATE-PROMPT-v1.md) 4층 구조의 worked example.

  1 질감   : kit.M(...) 절차적 재질 (아스팔트, 보도블록, 벽돌, 콘크리트, 회반죽, 목재, 골판지, 금속, 유리)
  2 모양   : kit.building / street / crate / props 생성 함수
  3 랜덤   : spec["seed"] -> 부분마다 고정된 하위 시드 (건물, 소품, 낙하물이 서로의 결과를 흔들지 않음)
  4 카메라 : v1과 같은 궤도 + 생명체 등장 때 뒤로 빠짐 (타이밍만 json에서 받음)

Blender Z-up, meters. 30fps.
"""
import random


def build(K, spec):
    fps = spec.get("fps", 30)
    n_frames = int(round(spec["duration"] * fps))
    seed = spec.get("seed", 7)
    city = spec.get("city", {})
    R = lambda k: random.Random(seed * 1000 + k)          # sub-seeds: 1 street, 2 buildings, 3 skyline, 4 props, 5 falls

    # ---- light
    K.world(tuple(city.get("sky_rgb", (170, 205, 240))), city.get("sky_strength", 0.9))
    K.sun(energy=city.get("sun_energy", 3.2), angle_deg=8, rot_deg=(52, 0, 38))

    # ---- 2+3: street, buildings, skyline, props
    st = K.street(R(1), city)
    z_side = st["side_z"]
    K.city_block(R(2), -34, 34, 8.0, city, depth=(7, 11), floors=(3, 9), prefix="bld")
    K.city_block(R(3), -70, 70, 34.0, city, depth=(8, 12), floors=(8, 16), prefix="far", far=True)
    fall_area = (-6.5, 6.0, -2.6, 4.0)
    creature_area = (-1.8, 3.8, 1.2, 4.8)
    K.props(R(4), (-30, 30, st["y_near"], 7.2), [fall_area, creature_area], city)
    xs = [-30 + i * 12 for i in range(6)]
    K.utility_poles(R(4), "poles", xs, 7.3, z_side)          # behind the plaza, in front of the shops

    # ---- falling objects: same timing as v1, shapes from the generator
    fall = spec.get("fall", {})
    mix = fall.get("mix", ["crate", "long_crate", "flat_box", "parcel", "drum"])
    rnd = R(5)
    ground = z_side
    for i in range(fall.get("count", 12)):
        kind = mix[i % len(mix)] if fall.get("cycle", False) else rnd.choice(mix)
        ob, half = K.crate(rnd, f"fall_{i:02d}_{kind}", kind)
        x = -5 + (i % 4) * 3.3
        y = -1.5 + (i // 4) * 2.2
        z_land = ground + half
        z_top = 12.0
        t_land = 0.4 + i * 0.13
        f_start, f_land = 1, 1 + int(t_land * fps)
        K.key_loc(ob, f_start, (x, y, z_top))
        for f in range(f_start, f_land + 1):
            k = (f - f_start) / max(1, f_land - f_start)
            K.key_loc(ob, f, (x, y, z_top - (z_top - z_land) * k * k))
        bounces = ((1.2, 0.36), (0.35, 0.18))
        for j, (hgt, dur) in enumerate(bounces):
            f0 = f_land + int(sum(d for _, d in bounces[:j]) * fps)
            fd = int(dur * fps)
            for f in range(f0, f0 + fd + 1):
                u = (f - f0) / fd
                K.key_loc(ob, f, (x, y, z_land + hgt * 4 * u * (1 - u)))
        K.key_rot(ob, f_start, (rnd.uniform(-40, 40), rnd.uniform(-40, 40), rnd.uniform(0, 90)))
        K.key_rot(ob, f_land, (0, 0, rnd.uniform(0, 30)))

    # ---- creature rises (times from json)
    cr = spec.get("creature", {})
    t0, t1 = cr.get("rise_start", 4.8), cr.get("rise_end", 6.2)
    h = cr.get("height", 5.0)
    cx, cy = 1.0, 3.0
    cre = K.creature("cre", h, (cx, cy, -h - 1.0))
    f_up0, f_up1 = 1 + int(t0 * fps), 1 + int(t1 * fps)
    K.key_loc(cre, 1, (cx, cy, -h - 1.0))
    K.key_loc(cre, f_up0, (cx, cy, -h - 1.0))
    for f in range(f_up0, f_up1 + 1):
        u = (f - f_up0) / max(1, f_up1 - f_up0)
        e = 1 - (1 - u) ** 3
        K.key_loc(cre, f, (cx, cy, (-h - 1.0) * (1 - e) + z_side * e))
    K.key_loc(cre, n_frames, (cx, cy, z_side))

    # ---- 4: camera (v1 orbit; pull-back starts 0.1 s after the rise)
    cam, tgt = K.camera(lens=28, target=(0, 0, 1.5))
    for f in range(1, n_frames + 1, 3):
        t = (f - 1) / fps
        back = 0.0 if t < t0 + 0.1 else min(1.0, (t - t0 - 0.1) / 1.2)
        back = back * back * (3 - 2 * back)
        K.orbit_key(cam, tgt, f, azimuth_deg=-30 + 4 * t, elev_deg=20 + 6 * back,
                    dist=15 + 6 * back, target=(0, 0, 1.5 + 2.0 * back))
