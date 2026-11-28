# CHANGES-ep02 — 0단계 최종 테스트 (A/B/C 비교) 2026-11-29

0단계 기획안(`work/0단계-최종테스트-기획안-2026-11-28.md`)의 P0~P6 중 **코드·에셋 부분**과, 그 코드가 실제
렌더에서 드러낸 값을 기록한다. 판정 수치는 `tools/frame_metrics.py`로 잰 값이며 측정 규칙은 기획안 §3.2와 같다.

## 1. 추가·변경

| 위치 | 무엇 | 왜 |
|---|---|---|
| `engine/geo.py` `persp_pitch()` | `horizon_y` → 카메라 숙임각. `tan(pitch) = (0.5-horizon_y)·36/lens` (정확식) | 기획안의 "8.2° / −2°" 를 식으로 고정. 화각이 lens 에 따라 달라지므로 상수로 두면 틀린다 |
| `engine/geo.py` `fit_persp()` | 원근 프레이밍 해석: pitch 고정, 카메라 높이 `cam_z` 고정, 거리 `dist` 는 주거나(`target_sy`) 풀어서 | ORTHO 의 `fit_ortho` 와 같은 역할. PERSP 에서는 화면 위치가 거리·높이·pitch 세 값에 함께 걸린다 |
| `engine/geo.py` `View.ground/behind/span` | PERSP 분기 추가 | `crowd()` 가 화면 좌표로 지면을 찾고, sky/skyline 판이 원근 프러스텀을 덮으려면 필요 |
| `engine/kit.py` `crowd(instance=True)` | 사람 메시 6종을 만들어 나머지를 공유 | 170명을 만들면 재질 500개+ → `materials: 120` 초과. 공유 시 재질 18개 |
| `engine/kit.py` `crowd(min_dist)` | 카메라에서 최소 거리 밖에만 배치 | PERSP 눈높이에서는 3~5 m 인물이 화면을 덮는다 |
| `engine/kit.py` `gwanghwamun()` | 월대·무지개문 3개·주칠 2층 문루·2단 지붕(처마 들림)·담장, 박스 1,4k tris | C안 승인 항목(P5) |
| `engine/kit.py` `ground_plane()` | 지평선까지 이어지는 먼 바닥 | 다이오라마 지면이 끝나면 원근에서 발밑이 비어 보인다 |
| `engine/kit.py` `mist_pass()` | World Mist **렌더 패스** + 컴포지터 혼합 (Volume 아님) | P6. API 가 어긋나면 경고만 남기고 렌더는 그대로 진행 |
| `engine/kit.py` sky/clouds | PERSP 프러스텀·거리 대응 | 원근에서 sky 판이 화면을 못 덮으면 배경색이 보인다 |
| `engine/asset.py` | GLB 반입 → 축 변환 베이크 → 높이 정규화 → **12색 팔레트 재매핑** → 메시 공유 배치 | Kayquer 모델당 재질 13~15개 → 40채면 520~600개. 재매핑 후 18개 |
| `assets/city/**` (40 GLB), `assets/LICENSES.md`, `assets/city/manifest.json` | Kayquer `kit-cidade-lowpoly` CC0 40종 (1.8 MB) + SHA-256 | `tools/asset_audit.py --write` 로 생성. 이미지 0·텍스처 0·UV 0·Draco 0 실측 |
| `tools/asset_audit.py` | GLB JSON 청크 파서 (Blender 불필요) | 반입 검증·명세 자동화 |
| `tools/frame_metrics.py` | P3 측정 도구. 하늘/가장자리 하늘/상단 60% 건물/군중 보조 계수 + 비교 시트 | 기획안 §3.2 규칙을 코드로 고정 |
| `tools/geo_preview.py` | PERSP + GLB 프리뷰 지원, 카메라 뒤 삼각형 클립 | Blender 없이 구도·삼각수·재질수를 렌더 전에 확인 |
| `episodes/ep02b_lane.*`, `ep02b_lane_h55.*` | B안: ep01 세트(3층 이하) + PERSP24(50 mm) + 지평선 0.30 / 0.55 | 카메라 변수만 |
| `episodes/ep02c_lane.*` | C안: PERSP24(24 mm) + Kayquer 38채 + 군중 170 + 광화문 + Mist | 밀도·에셋 변수 |

## 2. 기획안과 달라진 값 (근거)

| 항목 | 기획안 | 실제 | 근거 |
|---|---|---|---|
| B 카메라 `elev` | `elev 24` + `pitch 8.2°` | **pitch 만 사용**(8.19° / −2.06°), `elev 24` 는 ORTHO 규약이라 폐기 | `orbit_key()` 의 `elev` 가 곧 숙임각이다. 24° 를 쓰면 지평선이 화면 밖(y=−0.73)으로 나간다 |
| B 렌즈 | 50 mm | 50 mm 유지 | 기획안 값. 다만 세로 1080×1920 에서 **수평 화각 22.9°** — 폰(≈65°)의 1/3 이다 |
| B 거리 | (미정) | **30 m (두 점 공통)** | 0.30/0.55 두 점이 카메라 위치·높이를 공유해야 변수가 pitch 하나로 남는다 |
| C 렌즈 | B와 동일 | **24 mm** (수평 45°) | 50 mm 로는 폭 46 m 광화문+대로가 프레임에 들어오지 않는다. 프리셋 이름 `PERSP24` = 24 mm |
| C 지평선 | B에서 고른 값 | **0.55** | B 측정에서 0.30 은 하늘 0%(§3) |
| C 군중 대역 | 55~95% 두 층 | **화면 0.50~0.90, 최소거리 11 m, 자막 박스 회피** | 눈높이 PERSP 에서 0.95 는 카메라 3 m 앞 — 인물이 화면을 덮는다 |
| C 안개 | Mist start 60 / depth 220 | **start 12 / depth 200 / strength 0.8 / 색 = 하늘 지평선색** | Mist 패스는 배경(하늘)까지 덮어 회색으로 만든다. 안개색을 하늘색으로 두어야 자연스럽다 |
| C 배경 | 도로 정면 | **앞 58 m 는 광장, 그 뒤가 차도** | 눈높이에서 차도가 화면 30% 를 회색으로 채웠다 |

## 3. 렌더 실측 (1080×1920, Cycles CPU, samples 24)

| 안 | 초/프레임 | objects | tris | materials | 비고 |
|---|---:|---:|---:|---:|---|
| A (11-27 아티팩트) | 28.6~34.2 | — | — | — | ORTHO35 |
| B 0.30 | 77.4 (1프레임, 셰이더 컴파일 포함) | 60 | 17,216 | 50 | |
| C | 41.0 (1프레임) | 288 | 67,178 | 29 | |

## 4. 남은 것

- `render.yml` assemble 수정(2줄)은 **로컬 커밋만** 되어 있다. GitHub App 에 `workflows` 권한이 없어 push 가 거부됐다
  (`refusing to allow a GitHub App to create or update workflow ... without workflows permission`).
  사용자가 GitHub App 권한을 올리면 그 커밋을 push 하면 된다. 그 전까지 24프레임 클립은 청크 아티팩트를 로컬에서 합친다.
