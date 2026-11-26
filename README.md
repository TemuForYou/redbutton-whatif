# redbutton-whatif

「빨간 버튼 만약 시리즈」(@we._.view) 릴스를 **GitHub Actions에서 Blender로 직접 렌더**하는 저장소.
Flow 크레딧 0으로 9:16 1080×1920 · 45~55초 · 자막/BGM/내레이션까지 한 번에 만든다.

## 구조

| 경로 | 역할 |
|---|---|
| `.github/workflows/render.yml` | `workflow_dispatch`: plan → render(조각 병렬) → assemble |
| `engine/kit.py` | (Blender 안) 로우폴리 헬퍼 — 박스·구·생물·카메라 궤도·조명·Cycles 설정 |
| `engine/blender_main.py` | (Blender 안) 에피소드 불러와 장면을 짓고 지정 프레임만 렌더 |
| `engine/plan.py` | 프레임을 조각으로 나눠 matrix JSON 생성 |
| `engine/audio.py` | edge-tts 내레이션 + 합성 효과음 + 자작 BGM → audio.wav · timeline.json |
| `engine/post.py` | 블룸·비네트·한글 자막(Pillow) → 조각 mp4 또는 정지 PNG |
| `episodes/<ep>.py` | 장면 코드 |
| `episodes/<ep>.json` | 길이·fps·대사·자막·카드·배지·효과음·BGM·후처리 값 |

## 실행

```bash
# 1) 환경 점검: 한 프레임, 저해상도
gh workflow run render.yml -f ep=ep00_test -f mode=still -f frames=75 -f res=480x854 -f samples=8

# 2) 5초 미리보기 + 음성
gh workflow run render.yml -f ep=ep00_test -f mode=preview -f chunks=2 -f tts=true

# 3) 최종 화질 정지 1컷
gh workflow run render.yml -f ep=ep00_test -f mode=still -f frames=100

# 4) 5초 본 렌더 (소요 측정)
gh workflow run render.yml -f ep=ep00_test -f mode=full -f chunks=4 -f tts=true
```

결과 회수:

```bash
RUN=$(gh run list --workflow render.yml -L 1 --json databaseId -q '.[0].databaseId')
gh run watch "$RUN" --exit-status
gh run download "$RUN" -n final-ep00_test-full -D dl
```

## 알아 둘 것

- 렌더러는 **Cycles CPU** 고정. EEVEE·Workbench는 헤드리스에서 OpenGL이 필요해 쓰지 않는다.
- Blender 버전은 `render.yml`의 `BLENDER_SERIES` / `BLENDER_VERSION` 두 줄로 관리한다. **4.2.23**(검증된 버전) → **4.5.17**(현역 LTS) 전환은 L0 통과 후 두 줄만 바꿔 L1로 재검증.
- 한글은 Blender 텍스트나 ffmpeg libass를 쓰지 않고 **Pillow + Noto Sans CJK**로 그린다(깨짐 방지).
- `edge-tts`는 **7.3.1 이상**이어야 한다. 7.2.8 이하는 403이 난다.
- 조각은 항상 같은 인코딩(libx264 CRF 18 · GOP=fps · yuv420p)이라 `-c copy`로 이어붙인다. 조각 수를 바꿔도 안전하다.
- 아티팩트는 조각 3일·최종 14일 보관. 내려받은 뒤에는 GitHub 쪽을 지워 용량(Free 500MB)을 비운다.
