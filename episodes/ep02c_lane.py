"""ep02c_lane: 0단계 C안 — PERSP24(24 mm) + Kayquer CC0 20~40채 + 가시 군중 150~200 + 광화문 + Mist.

B안(ep02b_lane)의 원근 카메라(지평선 0.55, 눈높이)를 그대로 두고 **밀도·에셋·랜드마크·안개**를 더한 컷.
  · 길: 폭 20 m 도로 + 양쪽 보도 4 m, 카메라 앞 100 m 광장(군중이 설 바닥)
  · 건물: Kayquer `assets/city` GLB 19종 → 30여 채. 재질 13~15개를 12색 팔레트로 재매핑(engine/asset.py)
  · 랜드마크: `kit.gwanghwamun()` 을 도로 정면 끝(y=115)에
  · 군중: 170명, `crowd(instance=True)` — 메시 6종 공유, 화면 0.52~0.96(자막 박스 0.505~0.648 회피)
  · 안개: World Mist 패스(렌더 패스 + 컴포지터 혼합) — Volume 재질 아님(§4-1 예외, 문서 참조)
post.py 의 위쪽 띠 안개는 끈다(`post.fog=false`) — Mist 와 겹치지 않게.
"""
import math
import os
import random

from engine import asset as A
from engine import geo as G

# (모델, 높이 m) — 앞줄은 낮게, 뒷줄은 높게(마스터 §8-3 PERSP: dist = H x 2.2~2.6)
RIGHT_FRONT = [("comercial/hotel", 20.0), ("comercial/escritorio", 24.0), ("comercial/banco", 12.0),
               ("comercial/loja_esquina", 9.0), ("comercial/mercado", 10.0), ("comercial/restaurante", 11.0)]
RIGHT_BACK = [("residencial/predio_alto", 34.0), ("residencial/predio_apartamentos", 28.0),
              ("comercial/shopping", 18.0)]
LEFT_FRONT = [("publicos/biblioteca", 15.0), ("publicos/escola", 14.0), ("publicos/policia", 13.0),
              ("publicos/centro_tecnologia", 22.0), ("publicos/museu", 16.0), ("publicos/prefeitura", 26.0)]
LEFT_BACK = [("publicos/universidade", 24.0), ("publicos/hospital", 24.0),
             ("publicos/centro_pesquisa", 22.0), ("industrial/fabrica", 14.0)]


def build(K, spec):
    A.reset_cache()
    seed = spec.get("seed", 7)
    R = lambda k: random.Random(seed * 1000 + k)
    look = spec.get("look", {})
    K.set_look(look)
    cam_cfg = spec.get("camera", {})
    fr = spec.get("framing", {})
    pc = fr.get("persp", {})
    bou = fr.get("boulevard", {})
    city = dict(spec.get("city", {}))
    city["windows"] = spec.get("windows", {})
    az = cam_cfg.get("azimuth", 6)
    lens = cam_cfg.get("lens", 24.0)
    horizon_y = pc.get("horizon_y", 0.55)
    cam_z = pc.get("cam_z", 2.6)
    ax, ay = fr.get("event_anchor", (0.0, 60.0))
    road_hw = bou.get("road_half_width", 10.0)          # 도로 반폭
    walk = bou.get("walk", 4.0)                          # 보도 폭
    bldx = road_hw + walk                                # 건물 앞면 x
    gate_y = bou.get("gate_y", 115.0)
    far_y = bou.get("far_y", 150.0)

    # ---------------------------------------------------------------- 1 light
    K.world(tuple(city.get("sky_rgb", (198, 205, 212))), city.get("sky_strength", K.LOOK["_world"]))
    K.sun(energy=city.get("sun_energy", K.LOOK["_sun"]), angle_deg=city.get("sun_angle_deg", 10),
          alt_deg=city.get("sun_alt_deg", K.LOOK["_alt"]), az_deg=city.get("sun_az_deg", -25),
          kelvin_k=K.LOOK["_kelvin"])

    # ---------------------------------------------------------------- 2 camera solve first (set geometry needs V)
    feet = [(-bldx - 14, -bldx, 40.0, 60.0, 0.0, 22.0), (bldx, bldx + 14, 40.0, 60.0, 0.0, 22.0)]
    d, tgt, V, info = G.fit_persp(az, horizon_y, feet, anchor=(ax, ay), aspect=1080 / 1920, lens=lens,
                                 cam_z=cam_z, dist=pc.get("dist", 46.0), target_sy=pc.get("target_sy"),
                                 goal=pc.get("goal", "top"),
                                 cols=tuple(fr.get("fit_cols", (0.1, 0.3, 0.5, 0.7, 0.9))))
    K.VIEW = V
    cam_y = tgt[1] - d * math.cos(math.radians(info["pitch"]))
    K.LOG.append(f"[rb] C PERSP lens={lens} az={az} pitch={info['pitch']:.2f} cam_z={cam_z} dist={d:.1f} "
                 f"camera=({tgt[0] - d * math.cos(math.radians(info['pitch'])) * math.sin(math.radians(az)):.1f},"
                 f"{cam_y:.1f},{cam_z}) horizon_y={horizon_y} row top={info['row_top']} feet={info['row_feet']}")

    # ---------------------------------------------------------------- 3 ground: plaza + road + sidewalks
    road_y0 = bou.get("road_y0", 58.0)                  # 카메라 앞은 광장, 여기서부터 차도
    K.ground_plane("plaza", -140, 140, -30, far_y + 260, rgb=K.PAL["concrete"], z=-0.02, scale=2.4)
    pave = K.M("paving", rgb=K.PAL["concrete"], scale=1.3)
    asphalt = K.M("asphalt", rgb=K.PAL["asphalt"])
    curb = K.M("concrete", rgb=K.PAL["light"])
    rl = far_y + 30 - road_y0
    K.box("road", (2 * road_hw, rl, 0.08), (0.0, road_y0 + rl / 2, 0.04), asphalt)
    for sx in (-1, 1):
        K.box(f"walk{sx:+d}", (walk, rl, 0.24), (sx * (road_hw + walk / 2), road_y0 + rl / 2, 0.12), pave)
        K.box(f"curb{sx:+d}", (0.3, rl, 0.26), (sx * road_hw, road_y0 + rl / 2, 0.13), curb)
    mark = K.M("paint", rgb=K.PAL["light"])
    x = road_y0
    while x < far_y:                                    # centre dashes
        K.box(f"dash_{int(x)}", (0.16, 3.0, 0.012), (0.0, x + 1.5, 0.09), mark)
        x += 6.0
    for k in range(9):                                  # crosswalk before the gate
        K.box(f"cw_{k}", (2 * road_hw - 1.0, 0.5, 0.012), (0.0, gate_y - 12.0 - k * 1.0, 0.09), mark)

    # ---------------------------------------------------------------- 4 buildings: Kayquer GLB, palette-remapped
    def row(items, side, y0, dy, back=False):
        loaded, placed, foot = [], 0, []
        for i, (rel, hh) in enumerate(items):
            a = A.load_glb(rel + ".glb", height=hh * (1.25 if back else 1.0))
            loaded.append(a)
        for j in range(int(bou.get("rows", 2))):
            for i, (rel, hh) in enumerate(items):
                a = loaded[i]
                if a is None:
                    continue
                yy = y0 + j * dy + (i % 3) * 1.5 + (5.0 if back else 0.0) + (i // 3) * 4.0
                if yy > far_y:
                    continue
                xx = side * (bldx + (9.0 if back else 0.0) + a["w"] / 2)
                rot = -90.0 * side
                if A.place(a, f"b{side:+d}_{j:02d}_{i:02d}", xx, yy, 0.0, rot):
                    placed += 1
                    foot.append((xx - a["w"] / 2, xx + a["w"] / 2, yy - a["d"] / 2, yy + a["d"] / 2, 0.0, a["h"]))
        K.LAYOUT["blocks"][f"b{side:+d}"] = foot
        K.LOG.append(f"[rb] row side={side:+d} back={back}: placed {placed} of {len(loaded)} models")
        return foot

    row(RIGHT_FRONT, 1, bou.get("row_y", 44.0), bou.get("row_dy", 11.0))
    row(RIGHT_BACK, 1, bou.get("row_y", 44.0), bou.get("row_dy", 14.0), back=True)
    row(LEFT_FRONT, -1, bou.get("row_y", 44.0), bou.get("row_dy", 11.0))
    row(LEFT_BACK, -1, bou.get("row_y", 44.0), bou.get("row_dy", 14.0), back=True)

    # ---------------------------------------------------------------- 5 landmark
    if bou.get("gate", True):
        K.gwanghwamun(R(9), "gwanghwamun", 0.0, gate_y, 0.0, w=bou.get("gate_w", 38.0), h=bou.get("gate_h", 18.0),
                      walls=bou.get("gate_walls", 26.0))
        K.LOG.append(f"[rb] gate at y={gate_y} ({gate_y - cam_y:.0f} m from the camera)")

    # ---------------------------------------------------------------- 6 props (street furniture + a few cars)
    for name, hh in (("mobiliario/poste_luz", 7.0), ("mobiliario/semaforo", 5.5), ("mobiliario/ponto_onibus", 2.6),
                     ("mobiliario/banco_praca", 0.45), ("mobiliario/lixeira", 0.9), ("mobiliario/vaso_planta", 0.9),
                     ("vegetacao/ipe_amarelo", 5.5), ("vegetacao/araucaria", 9.0), ("veiculos/carro", 1.5),
                     ("veiculos/taxi", 1.5), ("veiculos/onibus", 3.2), ("mobiliario/quiosque", 3.0)):
        A.load_glb(name + ".glb", height=hh)            # cache by file: keep the mesh in bpy.data

    def prop(rel, hh, x, y, rot):
        a = A.load_glb(rel + ".glb", height=hh)         # cached by (file, height): one mesh per model
        if a is not None:
            A.place(a, f"{os.path.basename(rel)}_{int(x)}_{int(y)}", x, y, 0.0, rot)

    for k in range(5):
        yy = 40 + k * 22
        prop("mobiliario/poste_luz", 7.0, -(road_hw + walk - 0.8), yy, 0)
        prop("mobiliario/poste_luz", 7.0, road_hw + walk - 0.8, yy + 11, 0)
        prop("vegetacao/ipe_amarelo", 5.5, -(road_hw + walk - 1.6), yy + 6, 0)
        prop("vegetacao/araucaria", 9.0, road_hw + walk - 1.8, yy + 4, 0)
    prop("mobiliario/semaforo", 5.5, -(road_hw - 0.6), gate_y - 14, 0)
    prop("mobiliario/ponto_onibus", 2.6, road_hw + walk - 2.2, 70, 180)
    prop("mobiliario/quiosque", 3.0, -(road_hw + walk - 2.4), 74, 90)
    prop("veiculos/carro", 1.5, -5.0, 66, 0)
    prop("veiculos/taxi", 1.5, 4.6, 78, 180)
    prop("veiculos/onibus", 3.2, -4.0, 92, 0)
    for k in range(6):
        prop("mobiliario/banco_praca", 0.45, -(road_hw + walk - 1.2), 48 + k * 12, 90)

    # ---------------------------------------------------------------- 7 crowd: 150-200 visible people
    cap = spec.get("caption", {})
    band = cap.get("band", [970, 1245])
    cap_box = ((540 - cap.get("max_width", 793) / 2) / 1080, band[0] / 1920,
               (540 + cap.get("max_width", 793) / 2) / 1080, band[1] / 1920)
    crowd_cfg = dict(spec.get("crowd", {}))
    if crowd_cfg.get("count", 0):
        K.crowd(R(6), "crowd", crowd_cfg["count"], crowd_cfg, view=V, face_to=(0.0, gate_y),
                avoid_screen=[cap_box], z=0.0, instance=True)

    # ---------------------------------------------------------------- 8 mist + camera
    mi = fr.get("mist", {})
    if mi.get("enabled", True):
        K.mist_pass(mi.get("start", 55.0), mi.get("depth", 260.0), tuple(mi.get("rgb", (222, 228, 228))),
                    mi.get("strength", 0.9))
    cam, tg = K.camera(preset="PERSP24", lens=lens, target=tgt, clip=tuple(cam_cfg.get("clip", (0.1, 600))))
    K.orbit_key(cam, tg, 1, az, info["pitch"], d, target=tgt)
    K.LOG.append(f"[rb] camera C PERSP STATIC: single key at frame 1 (az={az} pitch={info['pitch']:.2f} dist={d:.1f})")
