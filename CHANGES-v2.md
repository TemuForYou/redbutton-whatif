# CHANGES v2 (2026-11-27) — 질감·형태·랜덤 개편, TTS 길이, 템플릿

기준: v1 = `redbutton-whatif-v1.zip` (L0 통과본). 이 zip의 파일로 덮어쓰면 된다. `render.yml`, `post.py`, `plan.py`, `requirements.txt`는 바꾸지 않았다.

## 시험 범위

| 항목 | 상태 |
|---|---|
| `engine/geo.py` 형상 생성(상자, 모서리 깎은 상자, 각기둥, 다면체 구), 면 방향 | **클로드 작업 공간에서 실행함.** 면을 바깥 방향으로 감는지 미리보기 그림의 뒷면 제거로 확인 |
| `episodes/ep00_test.py` build 전체 흐름 (가짜 bpy) | **실행함.** objects=73, tris=29,644, mats=63. 시드 7, 8, 21에서 서로 다른 동네가 나옴 |
| `engine/audio.py --strict` | **실행함.** TTS 길이를 4.37초·3.13초로 흉내 내서 새 json은 통과(마지막 end 8.20초), 옛 5.0초 json은 `sys.exit`로 실패 |
| `engine/kit.py` 안의 Blender 호출 (from_pydata, 노드, 키프레임) | **Blender 실행 못 함.** 4.2 문서 기준의 이름만 썼다. 아래 "먼저 볼 곳" 참고 |
| 렌더 시간 | **미측정.** 절차적 노드 때문에 v1보다 느려진다 [추정]. L1 로그로 확인 |

## 파일별 변경

### 새 파일
- `engine/geo.py`: 순수 파이썬 형상 생성. `Geo.box / cbox / cyl / ico / merge`, `Geo.tris`. 모든 면을 바깥 방향으로 감아서 Blender 쪽은 `Mesh.from_pydata`만 쓴다. **bmesh를 더 이상 쓰지 않는다.**
- `tools/geo_preview.py`: Blender 없이 build를 돌려 예산 확인 + 평면 미리보기 PNG. `python3 tools/geo_preview.py ep00_test [seed] [--out dir]`. 예산 초과면 종료 코드 1.
- `docs/TEMPLATE-PROMPT-v1.md`: 마스터 템플릿 프롬프트 (요청 C).
- `CHANGES-v2.md`: 이 파일.

### `engine/kit.py` (전면 개편)
추가된 함수:

| 시그니처 | 설명 |
|---|---|
| `M(kind, **params) -> Material` | 절차적 재질. 캐시 키 = (kind, 정렬된 params). kind 18종 (asphalt, paving, brick, concrete, plaster, cardboard, wood, metal, corrugated, plastic, glass, paint, canvas, foliage, bark, grass, lamp, matte) |
| `make_object(name, geo, loc=(0,0,0), rot=(0,0,0)) -> Object` | Geo → 메시 1개, 재질 슬롯 여러 개, 평면 음영 |
| `street(rnd, cfg) -> {"y_near","y_far","side_z"}` | 바닥(잔디) + 아스팔트 도로 + 보도 2개 + 연석 (객체 1) / 중앙 황색 복선, 차선, 횡단보도, 정지선 (객체 1) |
| `building(rnd, name, x, y, w, d, floors, cfg=None, far=False) -> (Object, height)` | 건물 한 채 = 객체 1. 층 단차(6층 이상 60%), 앞·옆 창문 격자(프레임+유리+창턱), 파라펫, 옥상(물탱크/실외기/계단실, 안테나 50%), 1층 셔터(45%) 또는 유리 가게, 차양, 글자 없는 간판, 배관. `far=True`면 창문 대신 유리 띠 |
| `city_block(rnd, x0, x1, y_front, cfg=None, depth=(7,11), floors=(3,9), prefix="bld", far=False) -> list` | 폭 5~9m 건물로 한 줄 채우기 |
| `wall_material(rnd) -> (Material, style)` | brick 3 / plaster 4 / concrete 3 비율, 팔레트 색 |
| `props(rnd, area, keep_out, cfg=None) -> list` | 연석 쪽 가로등(3개 중 1개)·볼라드, 나무 6·벤치 3·화분 3을 금지 구역 밖에 |
| `street_lamp, bollard, tree, bench, planter (rnd, name, x, y, z, ...)` | 소품 하나 = 객체 1 |
| `utility_poles(rnd, name, xs, y, z=0.15, height=8.0)` | 전신주 줄 + 완금 + 애자 + 전선 2가닥 = 객체 1 |
| `crate(rnd, name, kind) -> (Object, half_height)` | kind: crate(모서리 깎은 몸통 + 모서리 기둥 + 테두리 띠 + X 보강대), long_crate(길이 1.7~2.1m, 보강대 한 줄), flat_box(납작 골판지 + 테이프), parcel(택배 상자 + 테이프 + 글자 없는 라벨), drum(12각 드럼 + 띠 4개 + 마개) |
| `stats_line() -> str` | `objects=N tris=M mats=K` |
| `link(ob)`, `jitter(rnd, rgb, amt)` | 내부 도우미 |
| 상수 `WALL_STYLES, AWNING, SIGN, TREE_GREENS, DRUM_COLORS, CRATE_KINDS`, `STATS`, `PREVIEW_RGB`, `CAPTURE` | 팔레트, 통계, 오프라인 점검용 |

바뀐 함수:

| 함수 | v1 | v2 |
|---|---|---|
| `creature(name, height, loc, body_rgb)` | 빈 객체(empty) 루트 + 자식 4개를 반환 | **객체 1개를 반환**(팔 2개 추가, 블록은 모서리 깎음). 키프레임은 이 객체에 직접 |
| `box(name, size, loc, material)` | bmesh | Geo + make_object (시그니처 같음) |
| `ico(name, radius, loc, material, sub)` | bmesh | Geo + make_object (시그니처 같음) |
| `mat(name, rgb, rough, emis, emis_strength)` | Principled 단색 | `M("matte", rgb, rough)`로 연결 (emis 인자는 무시) |
| `reset()` | 객체·메시·재질·카메라·조명 삭제 | + 통계와 캐시 초기화 |
| `camera, empty, sun, point` | | 내부에서 `link()`로 통계 집계 (동작 같음) |
| `world, orbit_key, key_loc, key_rot, key_scale, render_settings` | | 변경 없음 |

없어진 것: `_obj_from_bm` (bmesh 경로 전체).

### `engine/blender_main.py`
- 로그: `[rb] build 0.3s, objects=N tris=M mats=K`
- json `"limits"`(기본 objects 1500, tris 300000)를 넘으면 `[rb] WARNING over budget` 출력 (실패시키지는 않음. 실패가 필요하면 `tools/geo_preview.py`를 plan 단계에 넣기)

### `engine/audio.py`
- `--strict` 추가: TTS로 늘어난 타임라인의 마지막 end가 duration보다 길면 `sys.exit`로 실패. 없으면 경고만 출력.
- **워크플로 반영(춘봉 커밋):** `render.yml` plan 작업의 audio 줄을 다음처럼 바꾼다.
  `run: python engine/audio.py --ep "${{ inputs.ep }}" ${{ inputs.tts && '--tts' || '' }} --strict --out build/audio.wav`

### `episodes/ep00_test.json`
| 키 | v1 | v2 |
|---|---|---|
| duration | 5.0 | **8.2** (246프레임) |
| lines[0] | 0.3–2.4 | **0.3–4.85** |
| lines[1] | 2.5–4.8 | **4.9–8.2** |
| cards[0] / [1] | 0.6–2.4 / 3.0–4.8 | 0.6–4.4 / 5.2–8.0 |
| badges[0] | 0.0–5.0 | 0.0–8.2 |
| sfx rumble / boom | 2.5 / 3.4 | 4.8 / 6.2 |
| 새 키 | | `seed`, `city`, `fall`, `creature` (스키마는 템플릿 3절) |

**요청값과 다른 곳:** 요청은 lines 0.3–4.7 / 4.9–8.1이었다. audio.py는 음성 길이에 0.15초 여유를 더해 비교하므로 line0은 4.37+0.15=4.52초, line1은 3.13+0.15=3.28초가 필요하다. 요청값이면 line0 구간 4.4초 < 4.52초라 뒤로 밀리고, 마지막 end가 8.30초가 되어 `--strict`에 걸린다. 그래서 line0 끝을 4.85, line1 끝을 8.2로 잡았다(시뮬레이션 결과 마지막 end 8.20초, 통과).

### `episodes/ep00_test.py` (개편)
- 손으로 늘어놓던 타일·집 7채·정육면체 12개를 모두 생성 함수 호출로 바꿈: `street → city_block(앞줄) → city_block(원경) → props → utility_poles → crate ×12 → creature → camera`.
- 하위 시드: 1 도로, 2 앞줄 건물, 3 원경, 4 소품·전신주, 5 낙하물.
- **유지:** 낙하 타이밍(0.4초 + 0.13초 간격, 높이 12m, 튀김 2번), 회전 키, 카메라 궤도 공식.
- **조정:** 바닥 높이가 보도 0.15m로 올라가서 착지 높이 = 0.15 + 물체 반높이. 생명체 상승 시각을 json(4.8–6.2초)에서 받고, 카메라 빠지기 시작을 "상승 0.1초 뒤"로 묶음(v1은 2.6초 고정 = 상승 2.5초 + 0.1초와 같은 규칙).
- 전신주를 v1 설계 초안의 도로 건너편(카메라 바로 앞)에서 상가 앞(y=7.3)으로 옮김. 카메라 앞을 가렸기 때문.

## Blender에서 오류가 나면 먼저 볼 곳 (확신이 낮은 순)
1. `ShaderNodeTexWave.bands_direction = "DIAGONAL"` (kit `_NT.wave`, metal 스크래치)
2. `ShaderNodeTexBrick` 입력 이름 "Mortar Size", "Brick Width", "Row Height"
3. `me.polygons.foreach_set("use_smooth", ...)`
4. Principled 입력 "Emission Color", "Emission Strength"
5. `color_ramp.interpolation = "CONSTANT"`
Traceback 마지막 줄의 노드·입력 이름을 그대로 주면 대체 구현으로 바꾼다.
