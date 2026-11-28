"""ep02b_lane_h55: 같은 장면·같은 카메라 위치에서 **pitch 만** 지평선 0.55 로 바꾼 점(레퍼런스 hyp_dal ≈0.58~0.61 대조용).
빌더는 ep02b_lane 과 하나다(json 의 framing.persp.horizon_y 만 다르다)."""
from episodes.ep02b_lane import build  # noqa: F401
