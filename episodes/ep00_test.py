"""5초 렌더 테스트 씬: 블록 12개가 차례로 떨어져 튀고, 2.5초에 물음표 생명체가 솟는다.
Blender Z-up, meters. 30fps, frames 1..150."""
import math
import random


def build(K, spec):
    fps = spec.get("fps", 30)
    n_frames = int(round(spec["duration"] * fps))
    K.world((170, 205, 240), 0.9)
    K.sun(energy=3.2, angle_deg=8, rot_deg=(52, 0, 38))

    # ground: checker tiles (low-poly diorama)
    g1 = K.mat("grass_a", (120, 190, 110))
    g2 = K.mat("grass_b", (104, 172, 98))
    for ix in range(-6, 7):
        for iy in range(-6, 7):
            K.box(f"tile_{ix}_{iy}", (2.0, 2.0, 0.4), (ix * 2.0, iy * 2.0, -0.2), g1 if (ix + iy) % 2 else g2)
    road = K.mat("road", (70, 72, 80))
    K.box("road", (26, 4.0, 0.42), (0, -5, -0.19), road)
    stripe = K.mat("stripe", (236, 236, 236))
    for i in range(8):
        K.box(f"stripe_{i}", (0.6, 3.2, 0.44), (-4.2 + i * 1.2, -5, -0.18), stripe)

    # background houses
    rnd = random.Random(7)
    wall = [(240, 214, 170), (210, 226, 240), (246, 200, 190), (220, 220, 210)]
    roof = [(200, 80, 70), (80, 110, 170), (90, 150, 100)]
    for i in range(7):
        x = -12 + i * 4
        h = rnd.uniform(2.5, 5.0)
        K.box(f"house_{i}", (3.0, 3.0, h), (x, 9, h / 2), K.mat(f"wall{i % 4}", wall[i % 4]))
        K.box(f"roof_{i}", (3.3, 3.3, 0.6), (x, 9, h + 0.3), K.mat(f"roof{i % 3}", roof[i % 3]))

    # 12 falling blocks
    cols = [(225, 38, 38), (255, 196, 40), (60, 140, 230), (90, 200, 120), (250, 140, 60), (180, 110, 220)]
    for i in range(12):
        m = K.mat(f"blk{i % 6}", cols[i % 6], rough=0.5)
        x = -5 + (i % 4) * 3.3
        y = -1.5 + (i // 4) * 2.2
        ob = K.box(f"block_{i}", (1.0, 1.0, 1.0), (x, y, 12), m)
        t_land = 0.4 + i * 0.13                      # seconds
        f_start = 1
        f_land = 1 + int(t_land * fps)
        K.key_loc(ob, f_start, (x, y, 12))
        # free fall to ground (z=0.5), then two small bounces
        for f in range(f_start, f_land + 1):
            k = (f - f_start) / max(1, f_land - f_start)
            K.key_loc(ob, f, (x, y, 12 - (12 - 0.5) * k * k))
        for j, (hgt, dur) in enumerate(((1.2, 0.36), (0.35, 0.18))):
            f0 = f_land + int(sum(d for _, d in ((1.2, 0.36), (0.35, 0.18))[:j]) * fps)
            fd = int(dur * fps)
            for f in range(f0, f0 + fd + 1):
                u = (f - f0) / fd
                K.key_loc(ob, f, (x, y, 0.5 + hgt * 4 * u * (1 - u)))
        K.key_rot(ob, f_start, (rnd.uniform(-40, 40), rnd.uniform(-40, 40), rnd.uniform(0, 90)))
        K.key_rot(ob, f_land, (0, 0, rnd.uniform(0, 30)))

    # creature rises from behind the road at 2.5 s
    cre = K.creature("cre", 5.0, (1.0, 3.0, -6.0))
    f_up0, f_up1 = int(2.5 * fps), int(3.4 * fps)
    K.key_loc(cre, 1, (1.0, 3.0, -6.0))
    K.key_loc(cre, f_up0, (1.0, 3.0, -6.0))
    for f in range(f_up0, f_up1 + 1):
        u = (f - f_up0) / (f_up1 - f_up0)
        e = 1 - (1 - u) ** 3
        K.key_loc(cre, f, (1.0, 3.0, -6.0 + 6.0 * e))
    K.key_loc(cre, n_frames, (1.0, 3.0, 0.0))

    # camera: slow orbit + pull back when the creature appears
    cam, tgt = K.camera(lens=28, target=(0, 0, 1.5))
    for f in range(1, n_frames + 1, 3):
        t = (f - 1) / fps
        back = 0.0 if t < 2.6 else min(1.0, (t - 2.6) / 1.2)
        back = back * back * (3 - 2 * back)
        K.orbit_key(cam, tgt, f, azimuth_deg=-30 + 4 * t, elev_deg=20 + 6 * back,
                    dist=15 + 6 * back, target=(0, 0, 1.5 + 2.0 * back))
