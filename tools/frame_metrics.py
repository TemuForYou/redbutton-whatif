"""0단계 판정용 프레임 측정 (P3). 규칙을 코드로 고정한다 — 눈대중 24%↔58% 흔들림을 없애기 위해서다.

python3 tools/frame_metrics.py <img1.png> [img2.png ...] [--json out.json] [--sheet out.png]
python3 tools/frame_metrics.py --compare out.png <label=path> ...     # 나란히 비교 시트

규칙 (work/0단계-최종테스트-기획안-2026-11-28.md §3.2)
  1 순수 하늘   : 각 열에서 y=0 부터 아래로 '하늘 같은' 픽셀이 이어지는 길이. 작은 끊김(≤40px, HUD·구름)은
                  건너뛰고 첫 큰 끊김에서 멈춘다. 하늘 판정 = HSV(OpenCV 8bit) H 92~150 & S<175 & V>58
                  또는 (V>178 & S<55) — 창백한 크림 하늘·흰 구름 포함. 5x5 close 로 창문 구멍을 메운다.
                  → 프레임 전체 평균(sky_share), 중앙 열 x0.3/0.5/0.7 평균(sky_center), 열별 값.
  1b 가장자리 하늘: x0.1 / x0.9 값 (각 10% 이상이 기준)
  2 건물 점유   : 상단 60% 행에서 '비하늘' 픽셀이 프레임 전체에서 차지하는 비율 (기준 35~55%)
  3 사람 수(보조): 자막 박스 아래 대역에서 군중 팔레트 3색(shadow/green/concrete) 마스크의 연결요소 중
                  4px 이상 덩어리 수. 육안 계수를 대신하지 않고 '보조'로만 쓴다.
필요: opencv-python, numpy, pillow. (GitHub 러너 requirements 에는 없다 — 로컬 판정용)
"""
import json
import os
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw

GAP = 40
SKY_H = (92, 150)


def skyish_mask(bgr):
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV).astype(np.int16)
    H, S, V = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    m = (((H >= SKY_H[0]) & (H <= SKY_H[1]) & (S < 175) & (V > 58)) | ((V > 178) & (S < 55))).astype(np.uint8)
    return cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))


def sky_runs(mask):
    h, w = mask.shape
    runs = np.zeros(w, np.int32)
    for x in range(w):
        col = mask[:, x]
        y = end = gap = 0
        while y < h:
            if col[y]:
                end, gap = y + 1, 0
            else:
                gap += 1
                if gap > GAP:
                    break
            y += 1
        runs[x] = end
    return runs


def measure(path, caption_band=None):
    bgr = cv2.imread(path)
    if bgr is None:
        raise SystemExit(f"cannot read {path}")
    h, w = bgr.shape[:2]
    m = skyish_mask(bgr)
    runs = sky_runs(m)
    prof = {f"x{fx:.1f}": round(float(runs[int(fx * (w - 1))] / h), 3) for fx in (0.05, 0.1, 0.3, 0.5, 0.7, 0.9, 0.95)}
    band = runs[int(0.02 * w): int(0.98 * w)]
    top = m[: int(0.6 * h)]
    nonsky_top = float((1 - top).mean()) * 0.6
    res = {
        "file": os.path.basename(path),
        "size": [w, h],
        "sky_share": round(float(runs.mean() / h), 3),
        "sky_center": round(float((prof["x0.3"] + prof["x0.5"] + prof["x0.7"]) / 3), 3),
        "sky_median": round(float(np.median(band) / h), 3),
        "edge_sky": {"x0.1": prof["x0.1"], "x0.9": prof["x0.9"]},
        "cols": prof,
        "horizon_y": round(float(np.median(band) / h), 3),
        "building_top60": round(nonsky_top, 3),
    }
    # ---- 보조: 자막 박스 아래 군중 실루엣 덩어리 수
    if caption_band:
        y0 = int(caption_band[1] * h)
        crop = bgr[y0:, :]
        if crop.size:
            hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
            body = cv2.inRange(hsv, (0, 25, 30), (179, 120, 210))          # 저채도 인물(그림자/녹/콘크리트)
            body = cv2.morphologyEx(body, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
            n, lab, stats, _ = cv2.connectedComponentsWithStats(body, 8)
            big = [s for s in stats[1:] if s[4] >= 6 and s[3] >= max(6, int(0.006 * h))]
            res["crowd_components_below_caption"] = len(big)
    return res


def sheet(paths_labels, out, cols=2, w=360):
    ims = []
    for lab, p in paths_labels:
        im = Image.open(p).convert("RGB")
        s = w / im.width
        ims.append((lab, im.resize((w, int(im.height * s)))))
    if not ims:
        return
    hh = max(i.height for _, i in ims) + 26
    rows = (len(ims) + cols - 1) // cols
    sh = Image.new("RGB", (cols * w, rows * hh), (250, 250, 250))
    d = ImageDraw.Draw(sh)
    for k, (lab, im) in enumerate(ims):
        x, y = (k % cols) * w, (k // cols) * hh
        sh.paste(im, (x, y + 22))
        d.text((x + 6, y + 4), lab, fill=(20, 20, 20))
    sh.save(out)
    print("[metrics] sheet", out)


def main():
    args = sys.argv[1:]
    out_json, out_sheet, compare = None, None, None
    if "--json" in args:
        i = args.index("--json")
        out_json = args[i + 1]
        del args[i:i + 2]
    if "--sheet" in args:
        i = args.index("--sheet")
        out_sheet = args[i + 1]
        del args[i:i + 2]
    labels = []
    if "--compare" in args:
        i = args.index("--compare")
        compare = args[i + 1]
        del args[i:i + 2]
        labels = [a.split("=", 1) for a in args]
        sheet(labels, compare)
        return
    band = (0.505, 0.648)
    rows = [measure(p, band) for p in args]
    for r in rows:
        print(f"{r['file'][:44]:44s} sky {r['sky_share']*100:5.1f}%  center {r['sky_center']*100:5.1f}%  "
              f"edge {r['edge_sky']['x0.1']*100:4.1f}/{r['edge_sky']['x0.9']*100:4.1f}  "
              f"build(top60) {r['building_top60']*100:5.1f}%  horizon {r['horizon_y']:.3f}"
              + (f"  crowd~{r['crowd_components_below_caption']}" if "crowd_components_below_caption" in r else ""))
    if out_json:
        json.dump(rows, open(out_json, "w"), ensure_ascii=False, indent=1)
        print("[metrics] wrote", out_json)


if __name__ == "__main__":
    main()
