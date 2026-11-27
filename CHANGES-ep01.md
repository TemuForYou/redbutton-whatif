# CHANGES — ep01_hudtest (5초 · 1프레임 플래시 · HUD · 무박스 명조 자막)

2026-11-27 · 기준 커밋 `dc85d9a`(v3b) · 바탕 문서 `레퍼런스-완전분해-설계서-2026-11-27.md` §4.2~4.6·§5.1·§6.2

## 이번 컷의 목적

한 번의 5초 렌더로 세 가지를 판정한다.

1. **1프레임 백색 플래시**가 x264 인코딩 후에도 살아남는가 (프레임 106, t=3.50s, 목표 평균 휘도 Y 210)
2. **HUD**: 좌상단 `● 라벨 22px` + `수치 65px #EDDEBA`, 우상단 `경과 00:00 / 00:05` 15px
3. **무박스 명조 자막**: 51px 흰색, 하드 섀도 (2,3)px, 최대 줄폭 793px, PLATFORM_SAFE 밴드 Y 970~1245 중앙

## 새 파일

| 파일 | 내용 |
|---|---|
| `episodes/ep01_hudtest.json` | 5.0s · 30fps · 150프레임 · 무내레이션(`lines[].say` 없음) · 비트 2개 |
| `episodes/ep01_hudtest.py` | 정적 도시 한 컷. 낙하물·생명체 없음. 카메라 키 1개(프레임 1)만 = 회전·이동 0 |
| `assets/fonts/NanumMyeongjo-Regular.ttf`, `-Bold.ttf` | 나눔명조(OFL, 상업용 무료). 러너에는 `fonts-noto-cjk`만 있어 저장소에 동봉 |

## `engine/post.py` 변경 (ep00_test는 그대로 동작)
- `serif_path()` / `sfont()` / `sglyph()` / `stext_w()` / `swrap()` / `serif_block()`
  - 폴백 순서: `assets/fonts/NanumMyeongjo-*.ttf` → `NotoSerifCJK-*.ttc` → 배포판 나눔명조 → (없으면) 산세리프 + 경고
  - 하드 섀도: 글자 알파 실루엣을 (2,3)px 오프셋으로 먼저 찍고 그 위에 흰 글자 — **블러 0**
- `hud_beat()` / `make_hud_left()` / `make_hud_right()` — `hud.mode == "ref"`일 때만. 기존 `hud.items` 칩 모드는 손대지 않음
  - 비트 판정은 `t >= start`이므로 **플래시 프레임(t=3.50)부터 새 라벨·수치**가 나온다 (전환 애니메이션 없음)
  - 값의 **뒤쪽 비숫자 부분을 단위로 떼어 32px**로 쓴다(숫자 65px): `1,325km/h`가 65px 한 덩어리면 오른쪽 끝이 396px이라 `hud.left.region_px`(x 81~360)를 36px 넘는다. 단위를 32px로 내리면 314px로 들어온다
  - 하늘 위 흰 글자 가독성을 위해 **하드 섀도 (2,3)px**(`hud.left.shadow`, `shadow_alpha` 0.8)를 기본으로 넣었다. 끄려면 `[0,0]`
  - `region_px`는 **x0,y0,x1,y1**로 해석한다 (81,77 → 360,422 = 설계서 §2.2 실측 x 7.5% / y 4~22%)
- `make_subtitle()` — `caption.font == "serif"` 또는 `box_opacity == 0`이면 박스 없이 렌더, 밴드 중앙 정렬
- `flash_frames()` / `apply_flash()` — `flash.at_sec` → `1 + round(sec*fps)`, `flash.frames` = 길이(1)
  - HUD·자막을 모두 합성한 **뒤** 프레임 전체를 흰색으로 균일 블렌드하고, 알파를 `(210-Y)/(255-Y)`로 계산해 평균 Y를 정확히 210에 맞춘다
- ffmpeg 인자에 **`-bf 0`** 추가 (B프레임 금지). 1프레임 플래시는 B프레임 양방향 예측에서 가장 먼저 뭉개지는 대상이라, 모든 프레임을 I/P로만 부호화한다. `-g fps`·CRF 18·yuv420p는 유지(조각 concat `-c copy`가 그대로 성립)
- `--check` 확장: `hud.mode == "ref"`면 HUD 좌상단을 `region_px`(x0,y0,x1,y1), 우상단을 X 40~1040/Y 30~200, 자막을 밴드와 793px로 검사. 기존 SAFE(90,270,990,1245) 검사는 기존 모드 전용
- 남은 `build/timeline.json`(다른 에피소드)이 자막을 섞지 않도록, 에피소드 json에 `lines`가 없으면 타임라인 자막을 쓰지 않는다

## 프레이밍 결정 (설계서 §5.1-5)

- `camera.elev` 35 → **24**, `front_row_floors` **(2,5)**, `framing.sky_pct` **[25,30]**
- `building_goal` **0.44** (설계서의 "ortho_scale 조정으로 상단 25~30%를 하늘·원경에 내주기"): `ortho_scale` 23.66
- 실측(오프라인 `tools/geo_preview.py`, 열 0.3/0.5/0.7): 앞줄 위 띠 **28.3 / 29.2 / 34.9%**, 건물 **38.9 / 41.7 / 39.5%**
- `set_front_y` **-12**: 정사영 24°에서 넓힌 화면에 세트 앞단(섬 경계)이 보여서 앞쪽 지면을 연장

## 오프라인 검증 (Blender 없이)

- `python3 engine/post.py --ep ep01_hudtest --check` → **150프레임, 문제 0건, 경고 0건**
- 더미 배경 150프레임 → post.py 4조각 → `concat -c copy`: 1080×1920 · 30fps · **5.00초 · 150프레임**
  - 디코딩 후 평균 Y: 프레임 105 **154.9** / 프레임 106 **208.8** / 프레임 107 **154.8** (목표 210, 손실 1.2)
- Blender 실렌더는 GitHub Actions에서 수행(로컬 샌드박스는 1.5GB RAM·Blender 없음)
