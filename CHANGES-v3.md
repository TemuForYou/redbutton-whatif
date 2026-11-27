# CHANGES v3: 마스터 지시문 v2 적용 (2026-11-27)

기준: `릴스-마스터-지시문-최종-v2-본문.md` + `redbutton-v3-적용요청-2026-11-27.md`.
대상: v2 질감 개편본. `.github/workflows/render.yml`, `engine/audio.py`, `engine/plan.py`는 바꾸지 않았다.

## 0. 시험한 범위와 못 한 것

| 항목 | 상태 | 근거 |
|---|---|---|
| 형상·배치·키프레임(가짜 bpy) | 시험함 | `tools/geo_preview.py` 시드 1~12, 21 전부 예외 없이 빌드 |
| 오버레이 슬롯 좌표 | 시험함 | `python3 engine/post.py --ep ep00_test --check` 246프레임, 문제 0 |
| 포스트(안개·블룸·비네트)·인코딩 | 시험함 | 미리보기 프레임 38~42로 still·mp4 생성 |
| 오디오 `--strict` | 시험함(TTS 끔) | 8.20초, 경고 없음 |
| 셰이더 노드·카메라·Cycles 렌더 | **못 함** | 이 작업 공간에 Blender 없음. 4장 목록부터 확인 |
| 렌더 시간 | **못 함** | 5장은 추정 |

미리보기(`preview/`)는 평면 색 + 태양 한 방향 음영이다. 질감·그림자·반사·안개는 Blender 결과와 다르다. 구도와 배치 확인용으로만 본다.

## 1. 수용 기준 반영표

| # | 기준 | 판정 | 내용 |
|---|---|---|---|
| 1-1 | ORTHO35, 방위 40, 고도 35, clip 0.1/200 | 반영 | `kit.camera(preset="ORTHO35")`, 렌즈 미사용 |
| 1-2 | `ortho_scale = H ÷ 0.55~0.70` | 반영(값 변경) | 화면 실측식으로 자동 계산(`geo.fit_ortho`). 시드 7은 **19.94**. 예시값 14.5는 아래 2-1 참고 |
| 1-3 | `target_z = H × 0.45` | 부분 | 규칙대로면 7.29. 하늘 띠를 맞추려면 10.22가 필요해 계산값을 씀(로그에 둘 다 출력) |
| 1-4 | 앞줄 floors (2,5), y 12.0 | 반영 | 왼쪽(대각선 위쪽) 필지는 층수 상한을 낮춤(`floors_fn`), 범위는 2~5 유지 |
| 1-5 | 원경 y 26~34, 높이 0.8~1.2배 | 부분 | y 26~30. 높이는 화면 띠(위에서 6~11%)에 맞춰 계산해서 시드 7은 **0.40~1.11배**. 1.2배로 두면 하늘이 0%가 됨 |
| 1-6 | 건물 55~70% / 하늘 15~18% | 부분 | 시드 7, 40프레임, 열 0.3/0.5/0.7: 건물 60.2 / 53.1 / 57.6%, 앞줄 위 띠 11.2 / 18.2 / 23.7%. 평균 57.0% / 17.7% |
| 1-7 | 하늘 2~3단 그라데이션 + 구름 3~5 + 원경 실루엣 | 반영 | 카메라 전용 배경판(3단), 구름 4개, 원경 단색 실루엣(창 없음) |
| 1-8 | 안개는 post에서 상단 40%, day 5~10% | 반영 | `post.fog=true`, 위 끝 10%에서 40% 지점 0%로 선형 |
| 2-1 | 강조색 1~2개, 차양 하나만 색 | 반영 | 강조: 사건 뒤 가게 차양 1개 + 낙하물 1개(`accent_index` 5) 띠. 나머지 차양 회색·베이지 |
| 2-2 | 강조 면적 5~12% | **미달** | 평면 미리보기 실측 **0.9%**. 화면 전체 대비인지 "주요 색면" 대비인지 판정 필요(6장) |
| 2-3 | 창문 3종, 점등 12~18%, 인접 3개 규칙 | 반영 | dark(거칠기 0.14) / mid(0.22) / warm(발광 1.0, 3200K). 건물마다 점등 수 = round(0.15 × 창 수), 가로·세로 3연속 같은 조합은 하나 교체 |
| 2-4 | 변주 2종 이상, 창 1.2~1.5배, 격자 2~5×1~4 | 반영 | 프레임 두께 0.04~0.08, 창턱 돌출 0.03~0.06은 모든 창, 블라인드(4~8줄) 25%, 커튼 20%. 창 1.10~1.35 × 1.45~1.75m |
| 2-5 | 식생 #7A8459 #93A08A #5A6A4E | 반영 | 가로수·화분·잔디 전부 이 3색 |
| 2-6 | 팔레트 총 12색 이하 | 부분 | 장면 12색 고정(아래 2-3) + 고정 예외 6색(창 유리 3, 생명체 3). 측정 18색 |
| 3-1 | `crowd()` 10명, 규격 치수 | 반영 | 다리 1블록 0.58 + 몸통 cbox 0.4×0.25×0.9 + 팔 2 + 머리 ico(지름 0.22), 얼굴 없음 |
| 3-2 | 1명 약 40 tris | **미달** | 규격 부품만으로 약 100 tris(cbox 44 + ico 20 + 팔 24 + 다리 12). 10명 1,000 tris |
| 3-3 | x −7~7, y 2.5~6.5, 자막 박스 뒤 금지, 40% 고개 | 부분 | 화면 기준 배치(세로 64~96%) + 자막 박스 회피. 시드 7은 규격 상자에 10명이 안 들어가 x −10~10, y −0.5~9.5까지 넓힘(로그) |
| 3-4 | 가속 하강, 스트레치, squash, 바운스, 접촉 그림자 | 반영 | 키 매 프레임. 아래 1-1 실측값 |
| 3-5 | 40프레임에 절반가량 공중 | 반영 | 12개 중 9개가 0.5m 이상 공중, 10개가 지면 위 |
| 3-6 | t_land = 0.4 + i × 0.13 유지 | 반영 | json `motion.fall.t_land0/t_land_step` |
| 4-1 | 세이프존 X 90~990 / Y 270~1245 | 반영 | 246프레임 전부 안쪽 |
| 4-2 | 배지 X 90 Y 270, h ≤ 46, w ≤ 300 | 반영 | 90,270 → 321,316 (231×46), 40px |
| 4-3 | HUD 배지 우측 +18, Y 270, json으로 갱신 | 반영 | 339,270 → 658,316. 값 바뀔 때 8프레임 카운트업, 고정폭 숫자 |
| 4-4 | 카드 X 540 Y 370, 숫자 96~112, 폭 ≤ 720 | 반영 | 숫자 104px, 설명 44px, 배경 62%, 반경 20 |
| 4-5 | 자막 56px, 760px, 16자, 2줄, 970~1245, 6F/5F | 반영 | 14자 이하·폭 안이면 1줄, 넘으면 가운데 공백에서 2줄. 실측 박스 223~857 × 970~1074 |
| 4-6 | 슬롯 간 18px | 반영 | 검사 0건 |

### 1-1. 낙하 모션 실측(fall_00, 키에서 읽음)

| 항목 | 규격 | 실측 |
|---|---|---|
| 낙하 중 z 스케일 | 1.08~1.20 | 1.086 → 1.20(착지 직전) |
| 착지 squash | z 0.88~0.94 / xy 1.04~1.08, 2~3F | z 0.90 / xy 1.06, 3F |
| 1차 바운스 | 낙하 높이의 15~25% | 20%(약 2.4m) |
| 2차 바운스 | 5~8% | 7%(감쇠 0.35) |
| 회전 | ±5~12°/초, 착지 시 정지 | 5~7°/초, 착지 0° |
| 접촉 그림자 | 반경 0.8→1.1, 농도 0.25→0.45 | 0.84/0.28 → 1.1/0.45, 0.3초 뒤 1.0/0.36 |
| 최고 속도 시점 | 낙하 시간의 80~85% | 82%부터 최고 속도 유지(감속 없음) |

## 2. 지시문과 다르게 잡은 값과 이유

1. **`ortho_scale` 14.5 → 자동 19.94(시드 7).** 35° 정사영에서 건물 화면 높이는 `H·cos35 + 깊이·sin35·cos40`라서 지붕 윗면이 보인다. 2~5층 앞줄은 화면에서 13~19m가 되고, 14.5면 건물이 화면을 넘친다(17장 실패 1번). json `camera.ortho_scale: "fit"`. 숫자를 넣고 `fit: false`로 두면 그 값을 그대로 쓴다.
2. **세트가 유한한 섬(디오라마)이 됨.** 정사영 35°로 끝없는 땅을 내려다보면 모든 광선이 땅에 닿아 하늘이 0%다. 또 40° 방위에서는 거리가 화면 대각선이 되어 왼쪽 건물이 화면 위로 뚫고 나간다. 그래서 다음처럼 바꿨다.
   - 앞줄은 화면 폭 안 건물만 남기고 잘라 냈다(`trim_block`).
   - 땅은 원경 뒤에서 끝난다.
   - 앞(−y)과 오른쪽(+x) 면에 3톤 받침 단면을 붙였다(`plinth`, §2-4).
3. **도로 위치 `road_y` −5 → 5.5.** 앞줄이 y 12로 물러나면서 기존 도로는 화면 아래 밖으로 나간다. 지금은 군중(도로) → 생명체(도로) → 낙하물(가게 앞 보도) → 건물 순서다.
4. **원경 높이.** 0.8~1.2배 고정이면 하늘 띠를 원경이 다 덮는다. 원경 꼭대기가 화면 위에서 6~11%에 오도록 필지마다 높이를 계산한다(`far_top_sy`). 결과 0.40~1.11배.
5. **생명체 등장 줌 방향.** §4-4(크기를 보여 줄 때 뒤로 빠진다)와 §9-4-6(`ortho_scale` 5~8% 줄인다)이 서로 반대다. 줄이면 5m 생명체 발이 화면 아래에서 잘려서 −6%(뒤로 빠짐)로 했다. json `camera.reveal_zoom_pct`(양수 = 줌인).
6. **줌 중심.** 화면 중앙이 아니라 사건 위치(낙하 구역, 이어서 생명체)를 기준으로 줌한다. 주제가 화면에서 밀려나지 않는다.
7. **카드 노출 3.8초 → 2.2초**(§9-2). 0.6~2.8 / 5.2~7.4.
8. **중앙선 노란색 → 밝은 무채색.** 배경 고채도 금지(§7-2)와 12색 제한 때문.
9. **전신주 제거.** 앞줄이 뒤로 가면서 기둥이 사건 바로 앞을 세로로 가른다. 함수는 남아 있다.
10. **효과음 thud 6개 → 12개.** 착지 시각 0.40~1.83초와 1:1(§11-1 효과음 0~2프레임). 기존 6개는 한 칸씩 어긋나 있었다.
11. **`lines` 0.3–4.85 / 4.9–8.2, `duration` 8.2, 생명체 4.8–6.2는 그대로.**

### 2-3. 장면 12색(KR_DAY_01)

light #EDE4CD, brick #BD6B51, green #587A67, teal #9FC8CB, shadow #6B5051, accent #E1B86E, olive #7A8459, sage #93A08A, moss #5A6A4E, concrete(light와 shadow 7:3), asphalt #46464C, wood(shadow와 accent 1:1).
생성 함수의 랜덤 색은 모두 이 12개에서만 고른다(`set_look`). 명도 변주(±%) 색은 만들지 않는다. 예외: 창 유리 3종, 생명체 몸·다리·물음표 3색, 가로등 발광, 하늘 3단.

## 3. 바뀐 파일과 함수 시그니처

### engine/geo.py (추가만)
- `View(azimuth, elev, target, scale=14.5, aspect=0.5625, ortho=True, lens=50, dist=60)`: `uv(p)`, `project(p) -> (sx, sy)`(위에서부터 0~1), `ground(sx, sy, z)`, `x_at(sx, y)`, `behind(sx, sy, depth)`
- `box_extent(view, x0, x1, y0, y1, z0, z1)`, `column_span(view, boxes, sx, step)`
- `fit_ortho(azimuth, elev, boxes, building_pct, sky_pct, anchor, aspect, cols) -> (scale, target)`

### engine/kit.py
- 신규: `set_look(look)`, `palette_report()`, `hexrgb`, `shade`, `mix`, `kelvin`
- 신규: `trim_block(prefix, x0, x1)`, `plinth(rnd, x0, x1, y0, y1, depth=0.2, faces=("-y","+x"))`
- 신규: `crowd(rnd, name, count, cfg, keep_out, view, face_to, avoid_screen, z, z_fn) -> [obj]`, `person_geo(rgb, head_rgb, look_up, h)`
- 신규: `contact_shadow(name, radius)`, `animate_fall(ob, half, x, y, ground, z_top, f_land, fps, mcfg, rnd, shadow, f_start=1, yaw=0, f_end=None)`
- 신규: `sky_backdrop(view, cfg, margin=3, depth=110)`, `clouds(rnd, view, count, cfg, band=(0.01,0.07), depth_y=42)`
- 신규: `frame_ortho(cam_cfg, framing, anchor, block="front") -> (scale, target)`, `creature_extent(h)`
- 변경: `camera(name, lens, target, preset="ORTHO35", ortho_scale, clip)` (v2: `camera(name, lens, target)`)
- 변경: `orbit_key(..., scale=None)` 정사영 `ortho_scale` 키 추가
- 변경: `sun(energy, angle_deg, rot_deg=None, color=None, alt_deg, az_deg, kelvin_k)`. 오일러 = (90−고도, 0, 방위)
- 변경: `building(..., far=False, accent=False, height=None)`. 창은 카메라가 보는 옆면 한쪽만(+x)
- 변경: `city_block(..., heights, accent_x, gap_p, y_jitter, floors_fn, height_fn)`, 기본 depth (7,10)
- 변경: `crate(rnd, name, kind, accent=False) -> (obj, half, radius)` (v2는 2개 반환)
- 변경: `street(rnd, cfg)`. `cfg.set_x`, `cfg.ground_y`, `cfg.front_y`를 읽는다
- 변경: `props(rnd, area, keep_out, cfg, curb_y=None, face=-1)`
- 변경: `render_settings`에서 `use_motion_blur=False`, `transparent_max_bounces=4`
- 삭제: Wave `DIAGONAL`(v2 미확인 1순위), 미세 grain Noise·스크래치, asphalt/concrete/plaster 미세 Bump
- 재질 거칠기·범프: §6-2 표 범위로 맞춤(도장 금속 0.65~0.85·금속성 0, 유리 0.14~0.25, 플라스틱 0.5)

### engine/post.py (전면)
- 슬롯 4개 함수: `make_badge`, `make_hud`, `make_card`, `make_caption`. `layout(spec, t, W, H)`, `check_boxes(...)`
- 새 옵션 `--check`: 전 프레임 슬롯 좌표 검사, 문제 있으면 종료 코드 1
- `post_fx(img, cfg, look)`: 안개 띠 추가(`post.fog`, `post.fog_band`, `look.fog_pct`, `look.fog_hex`)
- 기존 호출 형식(`--ep --frames --start --end --out`)은 그대로라 워크플로 수정 없음

### engine/blender_main.py
- 빌드 뒤 `K.LOG`(프레이밍·트림·생명체 위치·군중 확장) 출력, `colours=N` 추가

### episodes/ep00_test.py (전면)
순서: 빛 → 앞줄 → 프레이밍 계산 → 잘라내기 → 원경 → 길·받침 → 하늘 → 사건 배치(화면 기준) → 소품·군중 → 모션 → 카메라 키(3프레임마다).

### tools/geo_preview.py (전면)
정사영 z-버퍼 미리보기, 프레임별 건물%·띠%·순수 하늘%, 공중 개수, 자막 밑에 가려진 픽셀, 270×480 실루엣.

## 4. Blender에서 확인하지 못한 API (먼저 볼 곳 순)

v2에서 실측 통과한 것(Brick 입력 이름, `foreach_set("use_smooth")`, Emission 소켓, ColorRamp CONSTANT)은 뺐다.

1. `ShaderNodeObjectInfo.outputs["Color"]` → Principled `"Alpha"` (접촉 그림자 투명도). 실패 시 그림자 원판이 검게 불투명
2. `Object.color` keyframe_insert("color")
3. `Camera.type="ORTHO"`, `ortho_scale` keyframe_insert, `sensor_fit="AUTO"`(세로 화면에서 ortho_scale = 세로 길이라는 가정)
4. `Object.visible_shadow / visible_diffuse / visible_glossy / visible_transmission` (try로 감쌈, 실패해도 진행)
5. `Material.blend_method="BLEND"` (4.2에서 폐기 예정, try로 감쌈)
6. `bpy.data.objects.remove(ob, do_unlink=True)`, `bpy.data.meshes.remove`(trim_block)
7. `scene.cycles.transparent_max_bounces`, `scene.render.use_motion_blur`
8. 하늘 배경판: ColorRamp 출력 → Principled `"Emission Color"` 링크(v2는 값 대입만)
9. 카메라 거리 80 + 배경판 깊이 110 = 190m < clip_end 200. clip을 줄이면 하늘이 사라진다

## 5. 렌더 시간 영향(추정, 미확인)

| 요인 | 방향 |
|---|---|
| 삼각형 29,644 → 11,656(시드 7) | 감소 |
| 미세 Noise·Bump 제거, Wave 대각선 제거 | 감소 |
| 창 프레임 4막대·블라인드 | 소폭 증가 |
| 접촉 그림자 원판 12개(알파) | 소폭 증가 |
| 배경판(발광 1장)·구름 4개 | 거의 없음 |
| 정사영 | 영향 없음으로 봄 |

기대: v2와 비슷하거나 조금 빠름. 480×854 samples 4 · 40프레임 1장 실측을 기다린다.

## 6. json 키 (스키마 v2)

새 키: `look`, `camera`(preset, azimuth, elev, ortho_scale "fit", fit, clip, dist, orbit_deg, push_pct, reveal_zoom_pct), `camera_alt`, `framing`(building_goal, sky_goal, front_row_*, far_row_*, far_top_sy, far_gap_p, event_anchor, fit_cols, set_front_y), `windows`, `hud`, `caption`, `crowd`, `motion.fall`, `motion.creature`, `audio`, `limits`, `post.fog`, `post.fog_band`, `city.sun_alt_deg`, `city.sun_az_deg`, `city.sun_angle_deg`, `fall.land_y`, `fall.screen_x`, `fall.per_row`, `fall.accent_index`.
이동: 최상위 `creature` → `motion.creature`(py는 옛 위치도 읽음).
엔진이 아직 읽지 않는 키(문서용): `camera_alt`, `look.value_layers`, `look.shadow_ratio`, `look.accent_budget`, `look.agx`, `windows.types`, `windows.variants`, `audio`(LUFS 정규화 미구현), `camera.shot_move_deg`, `camera.cut_variation`, `motion.fall.ease`, `limits.tris_target`, `limits.materials`.

## 7. 실행 명령

```bash
# 오프라인(Blender 없이): 예산·구도·모션·자막 겹침
python3 tools/geo_preview.py ep00_test --frames 40 --w 540
python3 engine/post.py --ep ep00_test --check

# 로컬 Blender 4.2.23 선점검(춘봉)
blender -b --factory-startup --python-exit-code 1 -P engine/blender_main.py -- \
  --ep ep00_test --start 40 --end 40 --w 480 --h 854 --samples 4 --out build/frames
python3 engine/post.py --ep ep00_test --frames build/frames --start 40 --end 40 --out out/still_f40.png
```

로그에서 볼 줄: `[rb] framing ORTHO ... ortho_scale=19.94`, `[rb] trim front: kept 4`, `[rb] creature at (1.93,5.70) top_sy=0.664`, `[rb] build ... objects=63 tris=11656 mats=58 colours=18`.

## 8. 40프레임(1.30초) 정지 컷에서 기대하는 화면(시드 7)

- 정사영 `ortho_scale` 19.47(밀어 넣기 2.4% 적용 중), 방위 38.6°(8.2초 동안 38→42°), 고도 35°
- 앞줄 4채(벽돌·회반죽 청록·콘크리트), 가운데 가게에 강조색 차양 1개
- 건물 높이(열 0.3/0.5/0.7): 60 / 53 / 58%, 그 위 띠 11 / 18 / 24%, 순수 하늘 11 / 13 / 0%
- 위 띠: 연청 하늘 3단 + 크림색 구름, 오른쪽 위는 청록 원경 실루엣과 섬 뒤편 잔디
- 낙하물 12개 중 9개가 0.5m 이상 공중(4개는 떨어지는 중, 5개는 1차 바운스), 1개는 막 착지 squash
- 왼쪽 아래 군중 10명(도로·횡단보도), 왼쪽 아래 화분, 오른쪽 아래 볼라드 2개
- 오버레이: 배지 「렌더 테스트」, HUD 「낙하 6/12 키 0m」, 카드 「12개」, 자막 「블록 12개가 떨어진다면?」
- 자막 박스 뒤로 드럼 1개가 지나가는 중(낙하 경로라 정상)

## 9. 판정이 필요한 것

1. 강조 면적 5~12%의 분모(화면 전체 / 주요 색면). 화면 전체면 강조 요소를 키워야 한다
2. 생명체 등장 줌 방향(§4-4 뒤로 vs §9-4-6 줄임). 지금은 뒤로 6%
3. 군중 1명 40 tris 목표 vs 규격 부품(약 100 tris)
4. 원경 높이 0.8~1.2배 vs 하늘 띠. 지금은 화면 띠 우선
5. 저장소 HEAD 실측 objects=212와 v2 오프라인 계산 73의 차이(같은 tris·mats인데 객체 수만 다름). v3 실측 로그로 다시 비교
