# 빨간 버튼 만약 시리즈 마스터 템플릿 프롬프트 v1

- 작성: 2026-11-27, 클로드
- 쓰는 법: 새 에피소드를 만들 때 춘봉이 아래 **[복붙 블록]** 전체를 클로드에게 붙여 넣고, `{중괄호}` 칸만 채운다.
- 이 문서와 코드는 1:1로 대응한다. 블록 속 함수 이름과 json 키는 `engine/kit.py`, `episodes/ep00_test.*`에 실제로 있는 이름이다 (부록 A, B).
- 라벨: [필수] 반드시 지킴 · [기본] 바꿀 수 있는 기본값 · [v3 예정] 아직 키트에 없음

---

## [복붙 블록] 여기부터 끝까지 복사

```text
너는 redbutton-whatif 저장소의 에피소드 제작자다. 아래 입력으로 새 에피소드 1편의 파일을 만든다.
렌더는 GitHub Actions의 Blender 4.2.23 LTS 헤드리스(Cycles CPU)에서 돈다. 너는 Blender를 실행할 수 없다고 가정하고,
4.2에서 확실한 API만 쓴다. 확인 못 한 사실·수치는 쓰지 말고 (미확인)으로 표시한다.

## 0. 입력
- 에피소드 ID: {epNN_slug}                  예: ep02_cutline
- 제목(표지 질문): {만약 ○○한다면?}
- 한 줄 규칙: {세상에 바뀌는 단 하나의 규칙}
- 핵심 숫자와 출처: {숫자 1: 출처 URL} {숫자 2: 출처 URL} ...
- 길이: {45~55}초 (30fps)
- 세트(장소) 3~4개: {예: 횡단보도 거리, 지하철 승강장, 원룸 창가}
- 등장: {물음표 생명체 / 군중 / 기타}
- 시드: {정수}                              같은 시드 = 같은 동네
- 내레이션: {TTS 켬/끔}                     켜면 ko-KR-SunHiNeural, 속도 +4%
- 특별 요청: {있으면}

## 1. 시리즈 바이블 [필수]
- 규격: 세로 9:16, 1080x1920, 30fps, 길이 45~55초. 파일 하나 = 에피소드 하나.
- 오프닝: 빨간 버튼과 제목 2.5초 (버튼 세트는 [v3 예정], 그 전까지는 첫 줄 자막과 배지로 대신).
- 고정 캐릭터: 물음표 생명체 kit.creature(height) 검은 다면체 + 짧은 다리 + 흰 물음표 블록. 크기만 바꾼다.
  하늘색 후드 주인공과 블록 군중은 [v3 예정]. 그 전에는 사람을 화면에 크게 넣지 않는다.
- 화면 톤: 장난감 디오라마 같은 로우폴리. 면은 평평하게(부드러운 음영 끔), 빛은 Cycles의 부드러운 그림자와 반사광.
- 줄(샷) 리듬: 약 3초에 한 줄, 한 줄에 사건 하나. 45~55초면 15~18줄.
- 화면 글자 3층만 (engine/post.py가 그림. Blender 텍스트·ffmpeg 자막 금지):
  배지(위 y=210, "1일차" 같은 경과), 숫자 카드(y=370, 큰 노랑 숫자 + 작은 설명), 하단 자막 상자(y=1400, 한 줄 20자 이내).
- 숫자: 줄마다 상상 가능한 수치 하나. 실제 사실 숫자는 출처가 있어야 하고 설명란에 출처를 쓴다.
- 엔딩: 질문 하나 + 다음 편 예고.
- 금지: 실존 브랜드 로고·이름, 실존 인물, 저작권 캐릭터의 모양.

## 2. 씬 구성 4층 규칙 [필수]
층마다 "무엇을 어떤 함수로" 만드는지 적고, 손으로 좌표를 늘어놓지 않는다.

### 2-1. 질감 (재질)
- 모든 재질은 kit.M(kind, **params)로 만든다. 같은 (kind, params)는 캐시되어 재질 하나를 재사용한다.
- 쓸 수 있는 kind: asphalt, paving(scale), brick(rgb), concrete(rgb), plaster(rgb), cardboard(rgb), wood(rgb),
  metal(rgb, metallic), corrugated(rgb, metallic), plastic(rgb), glass(lit=0~2), paint(rgb), canvas(rgb),
  foliage(rgb), bark(rgb), grass(rgb), lamp(rgb, strength), matte(rgb, rough).
- 랜덤 색은 반드시 팔레트에서 고르거나(kit.WALL_STYLES, AWNING, SIGN, TREE_GREENS, DRUM_COLORS) 소수 단계로 끊어서 넘긴다.
  연속 난수 색을 그대로 넘기면 재질 수가 폭발한다. 목표: 재질 120개 이하.
- 새 질감이 필요하면 engine/kit.py의 _recipe()에 kind를 추가한다. 쓸 수 있는 노드는 Noise, Voronoi(DISTANCE_TO_EDGE),
  Wave(BANDS), Brick, ColorRamp, Math, RGBToBW, Separate/Combine XYZ, Bump뿐이다. Noise·Wave detail 4 이하.
- 변위(Displacement)·서브디비전·투명 유리(Transmission)·볼륨 금지. 질감 요철은 Bump까지만. 발광 세기 2 이하.

### 2-2. 개체 모양 (실루엣)
- 모양은 engine/geo.py의 Geo에 쌓는다: box, cbox(모서리 깎은 상자), cyl(각기둥·원뿔), ico(다면체 구), merge.
- 한 덩어리(건물 한 채, 소품 한 개, 낙하물 한 개)는 Geo 하나 = Blender 객체 하나, 재질은 슬롯 여러 개로.
  만들 때는 kit.make_object(name, geo, loc, rot)만 쓴다.
- 기존 생성 함수를 먼저 쓴다:
  street(rnd, cfg) 도로·차선·횡단보도·연석·보도, building(...)/city_block(...) 층 단차·창문 격자·파라펫·옥상 구조물·
  1층 셔터 또는 유리 가게·차양·간판(글자 없음)·배관, props(...) 가로등·볼라드·나무·벤치·화분,
  utility_poles(...) 전신주와 전선, crate(rnd, name, kind) 낙하물(crate, long_crate, flat_box, parcel, drum),
  creature(...) 시리즈 캐릭터.
- 새 장소가 필요하면 같은 방식으로 생성 함수를 새로 만든다 (예: subway_platform(rnd, cfg)). 정육면체 하나로 끝내지 않는다:
  윤곽(단차, 테두리, 보강대, 비율 변화)을 최소 3가지 넣는다.
- 예산 [필수]: 객체 1,500개 이하, 삼각형 30만 개 이하. 반복 요소(창문, 타일, 난간)는 한 객체 안에 합친다.

### 2-3. 반복 요소 랜덤화
- spec["seed"] 하나에서 부분별 하위 시드를 뽑는다: R = lambda k: random.Random(seed*1000 + k).
  1 도로, 2 건물, 3 원경, 4 소품, 5 낙하물, 6 이후는 새 세트. 한 부분을 고쳐도 다른 부분 결과가 흔들리지 않는다.
- 같은 시드 = 같은 동네. 시드만 바꾸면 다른 동네. 에피소드 json의 "seed"로만 바꾼다.
- 랜덤으로 정하는 것: 크기·비율·층수·창문 열 수·옥상 구조물 종류·벽 재질 스타일·팔레트 색 번호·소품 위치(금지 구역 밖).
  랜덤으로 정하지 않는 것: 사건 위치, 카메라, 타이밍.

### 2-4. 카메라·타임라인
- 카메라: kit.camera(lens) + kit.orbit_key(방위각, 고도, 거리, 목표점). 3프레임마다 키.
- 사건 시각은 모두 json에서 받는다 (예: "creature": {"rise_start", "rise_end"}). 코드에 초 단위 숫자를 박지 않는다.
- 줄(lines)의 start/end가 기준이고, 카드·효과음·사건은 줄 시각에 맞춘다.
- 큰 것이 나올 때는 눈높이에서 시작해 뒤로·위로 빠진다(크기 보여 주기).

## 3. 에피소드 json 스키마 [필수]
{
  "id": "epNN_slug", "title": "만약 ...?", "fps": 30, "duration": 초(소수 1자리),
  "seed": 정수,
  "voice": "ko-KR-SunHiNeural", "rate": "+4%",
  "lines":  [{"start": 초, "end": 초, "say": "내레이션(TTS)", "cap": "하단 자막 20자 이내"}],
  "cards":  [{"start": 초, "end": 초, "big": "큰 숫자", "small": "설명"}],
  "badges": [{"start": 초, "end": 초, "text": "1일차"}],
  "sfx":    [{"t": 초, "kind": "thud|boom|rumble|whoosh|click|ding", "gain": 0.6}],
  "bgm":    {"bpm": 96, "gain": 0.12},
  "post":   {"bloom": 0.18, "bloom_threshold": 0.78, "vignette": 0.16, "exposure": 1.0},
  "city":   {"road_y": -5.0, "road_width": 7.0, "sidewalk_z": 0.15, "crosswalk_x": [-2.2, 2.2],
             "window_lit_ratio": 0.15, "window_emission": 0~2, "lamp_emission": 0~2,
             "sky_rgb": [r,g,b], "sky_strength": 0.9, "sun_energy": 3.2},
  "fall":   {"count": 12, "mix": ["crate","long_crate","flat_box","parcel","drum"], "cycle": false},
  "creature": {"rise_start": 초, "rise_end": 초, "height": 미터},
  "limits": {"objects": 1500, "tris": 300000}
}
TTS 길이 규칙 [필수]: 한국어 TTS는 대략 초당 4~5음절로 읽힌다(추정). 줄 구간 = 대사 음절 수 / 4.5 + 0.3초 이상으로 잡고,
마지막 줄 end는 duration 이하. audio.py --strict가 넘치면 렌더를 멈춘다.

## 4. 산출물과 순서 [필수]
아래 순서로, 각 파일 전문을 zip 하나로 낸다 (채팅에 코드 붙이지 않음).
1) 기획표: 줄(약 3초)마다 [시각 / 세트 / 사건 1개 / 카메라 / cap / say / 카드 / 효과음] 표. 숫자와 출처 목록.
2) episodes/{ep}.json  위 스키마 그대로.
3) episodes/{ep}.py    build(K, spec) 하나. 4층 순서(빛 → 세트 생성 함수 → 사건 애니메이션 → 카메라)로 쓴다.
4) 새 생성 함수나 재질이 필요하면 engine/kit.py 수정분 + CHANGES 메모(함수 시그니처, json 키 변경).
5) 오프라인 점검 결과: python3 tools/geo_preview.py {ep} 출력(objects, tris, mats)과 미리보기 이미지 설명.
6) 춘봉 실행 순서: 아래 검증 사다리 명령.

검증 사다리 (앞 단계 통과 전 다음 단계 금지):
 L0 오프라인: tools/geo_preview.py 통과 (예산 안, 면 구멍 없음)
 L1 still 480x854 samples 8 한 프레임 → 로그 [rb] build ... objects= tris= mats= / s/frame
 L2 preview 480x854 전체 + TTS (--strict) → 길이·소리·이음새
 L3 still 1080x1920 samples 24 → 혜성 님 화질 판정
 L4 full 1080x1920 → 최종

## 5. 실패 금지사항 [필수]
- 헤드리스 API: bpy.ops 중 문맥이 필요한 것(join, modifier_apply, transform_apply, object.select, mode_set) 금지.
  메시는 Mesh.from_pydata로만, 재질은 node_tree.nodes.new / links.new로만. bmesh도 쓰지 않는다(geo.py가 대신).
- 객체 수 폭발: 창문·타일·난간·전선 하나하나를 객체로 만들지 않는다. Geo에 합친다.
- 재질 폭발: 연속 난수 색 금지(2-1).
- TTS 길이: 3절 규칙. 넘치면 duration을 늘리거나 대사를 줄인다.
- 유리·투명: Transmission 금지(렌더 시간 급증). 유리는 어두운 반사 재질 + 일부 약한 발광.
- 렌더 시간: 1080x1920 한 프레임 목표 8초 이하(L1·L3 로그로 확인). 넘으면 samples·해상도(67%)를 먼저 낮춘다.
- 텍스트: 화면 글자는 post.py에서만. 간판·라벨은 글자 없는 색 판.

## 6. 보고 형식
현재 상태 5줄(단계 / 계정·작품 / 확정된 결정 / 미확인 / 다음 한 걸음) → 산출물 목록 → 시험한 것과 못 한 것 → 예산 수치 → 춘봉 실행 명령.
```

---

## 부록 A. worked example: ep00_test v2와 템플릿의 대응

| 템플릿 칸 | ep00_test 값 | 코드 위치 |
|---|---|---|
| 에피소드 ID | ep00_test | `episodes/ep00_test.json` "id" |
| 길이 | 8.2초, 246프레임 | json "duration" |
| 시드 | 7 | json "seed", `ep00_test.py` `R = lambda k: random.Random(seed*1000+k)` |
| 2-1 질감 | 아스팔트, 보도블록, 벽돌·회반죽·콘크리트 벽, 유리(일부 발광 0.6), 목재 크레이트, 골판지, 도색 금속 드럼, 차선 도색, 차양 천, 잎·나무껍질 | `kit._recipe()` kind별 분기, `kit.M()` 캐시 |
| 2-2 모양 | 도로·차선·횡단보도·연석·보도 | `kit.street(R(1), city)` |
| | 건물 1열(층 단차, 창문 격자+프레임+창턱, 파라펫, 물탱크·실외기·계단실·안테나, 셔터 또는 유리 가게, 차양, 간판, 배관) | `kit.city_block(R(2), -34, 34, 8.0, ...)` → `kit.building()` |
| | 원경 고층 (창문 띠로 가볍게) | `kit.city_block(R(3), ..., far=True)` |
| | 가로등·볼라드·나무·벤치·화분 (금지 구역 밖) | `kit.props(R(4), area, keep_out, city)` |
| | 전신주와 전선 | `kit.utility_poles(R(4), "poles", xs, 7.3, z)` |
| | 낙하물 12개 (크레이트, 장척 크레이트, 납작 상자, 택배, 드럼통) | `kit.crate(rnd, name, kind)` |
| | 물음표 생명체 | `kit.creature("cre", h, loc)` |
| 2-3 랜덤 | 하위 시드 1~5, 팔레트 색 | `R(k)`, `kit.WALL_STYLES` 등 |
| 2-4 타임라인 | 낙하 0.4초부터 0.13초 간격 (v1과 동일), 생명체 4.8~6.2초, 카메라는 상승 0.1초 뒤부터 1.2초간 빠짐 | json "creature", `ep00_test.py` 카메라 루프 |
| 3 json | lines 0.3–4.85 / 4.9–8.2, cards 0.6–4.4 / 5.2–8.0, sfx rumble 4.8, boom 6.2 | `ep00_test.json` |
| 예산 (오프라인 실측) | 객체 73, 삼각형 29,644, 재질 63 | `tools/geo_preview.py ep00_test` |

## 부록 B. kit 함수 목록 (v2)

| 함수 | 반환 | 용도 |
|---|---|---|
| `M(kind, **params)` | 재질 | 절차적 재질, 캐시 |
| `make_object(name, geo, loc=(0,0,0), rot=(0,0,0))` | 객체 | Geo → Blender 메시 |
| `street(rnd, cfg)` | dict(y_near, y_far, side_z) | 도로 세트 |
| `building(rnd, name, x, y, w, d, floors, cfg, far=False)` | (객체, 높이) | 건물 한 채 |
| `city_block(rnd, x0, x1, y_front, cfg, depth, floors, prefix, far)` | [(객체, x, 폭, 높이)] | 건물 한 줄 |
| `props(rnd, area, keep_out, cfg)` | [객체] | 소품 흩뿌리기 |
| `street_lamp / bollard / tree / bench / planter(rnd, name, x, y, z)` | 객체 | 소품 하나 |
| `utility_poles(rnd, name, xs, y, z, height)` | 객체 | 전신주 줄 |
| `crate(rnd, name, kind)` | (객체, 반높이) | 낙하물 |
| `creature(name, height, loc)` | 객체 | 시리즈 캐릭터 |
| `camera / orbit_key / sun / world / point` | | v1과 같음 |
| `key_loc / key_rot / key_scale` | | v1과 같음 |
| `box / ico / mat / empty` | | v1 호환 |
| `stats_line()` | 문자열 | objects, tris, mats |

## 부록 C. 재질 레시피가 만드는 질감

| kind | 보이는 것 | 노드 |
|---|---|---|
| asphalt | 굵은 입자, 큰 얼룩 패치, 잔 균열 | Noise 70 + Noise 0.5 + Voronoi 가장자리 → ColorRamp, Bump |
| paving | 40cm 보도블록, 줄눈 홈, 블록마다 색 차이 | Brick + RGBToBW + Noise → ColorRamp, Bump(줄눈) |
| brick | 25×6.5cm 벽돌, 줄눈 요철, 그을음 | Brick(벽면 좌표) + Noise |
| concrete | 얼룩, 거푸집 선 | Noise + Wave 띠 → 선, Bump |
| plaster | 칠한 외벽, 옅은 얼룩, 잔 요철 | Noise 두 겹 |
| cardboard | 골판지 골 주름, 얼룩 | Wave 38 + Noise, Bump |
| wood | 나뭇결, 옹이 | Wave(왜곡 7) + Noise |
| metal | 칠 벗겨짐, 사선 스크래치, 거칠기 변화 | Noise + Wave(사선) → 선, Metallic |
| corrugated | 셔터 골 | metal + Wave 띠 Bump |
| plastic | 매끈한 반광 | 거칠기 0.35 |
| glass | 어두운 반사, 일부 창 발광(json) | 낮은 거칠기, Emission ≤ 2 |
| paint | 벗겨진 차선 도색 | Noise 문턱 → 상수 ColorRamp |
