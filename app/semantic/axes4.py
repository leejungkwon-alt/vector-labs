# app/semantic/axes4.py
"""사주 4축 경향 판정 (E/I · S/N · T/F · J/P) — 순수 함수.

이 모듈은 4축 MBTI 경향 판정만 담당한다. **아직 API·콘텐츠에 연결되어 있지 않다.**
로직은 저장소 밖 시뮬레이션(`saju_4axis_sim5.py`)의 `raw_scores` / `classify` /
`jp_signal` / `screen_rule` 을 **그대로 옮긴 것**이며, 새로 설계하지 않았다.

원칙
- 순수 함수: 입력 dict 만 쓰고 전역 상태·파일 I/O·네트워크를 쓰지 않는다.
- 입력 dict 를 변경하지 않는다.
- **사용자 입력 MBTI·대운·세운은 판정에 쓰지 않는다**(함수 인자로도 받지 않는다).
- 근거 문구(텍스트)는 만들지 않는다. 신호 ID 만 반환한다.
"""

from app.engine.elements import analyze_element_distribution
from app.engine.tengod_counts import count_ten_gods, get_deukryeong
from app.engine.yongsin import derive_useful_god
from app.semantic.contrast import assess_contrast

# ============================================================
# 상수 — 기준선(base)과 애매구간 [p40, p60]
#   표본 A(seed=42, 1960~2005, n=1000) 중앙값/사분위.
#   T/F 밴드는 5차 시뮬레이션(득령 수정 반영) 값이다.
#   ⚠️ 이 값을 바꾸는 것은 **정책 변경**이다(재계산 = 정책 변경).
# ============================================================
BASELINE = {
    "ei": {"base": -0.056, "band": (-0.115, 0.000)},
    "sn": {"base": -1.000, "band": (-1.000, 0.000)},
    "tf": {"base": -2.000, "band": (-4.000, -2.000)},   # 5차(득령 수정) 반영
}

# 십성 계열 묶음 (sim5와 동일)
_GWAN = ("TEN_GOD_DIRECT_OFFICER", "TEN_GOD_SEVEN_KILLINGS")
_JAE = ("TEN_GOD_DIRECT_WEALTH", "TEN_GOD_INDIRECT_WEALTH")
_IN = ("TEN_GOD_DIRECT_RESOURCE", "TEN_GOD_INDIRECT_RESOURCE")

# J/P 계절
_JP_SOIL = ("丑", "辰", "未", "戌")
_JP_SPRING_AUTUMN = ("寅", "卯", "申", "酉")

# 축 정의: 앞쪽/뒤쪽 표기와 글자 매핑
_AXIS_LETTERS = {
    "ei": ("E", "I"),
    "sn": ("S", "N"),
    "tf": ("T", "F"),
    "jp": ("J", "P"),
}
_AXIS_ORDER = ("ei", "sn", "tf", "jp")


def _pillars(saju_result: dict) -> dict:
    """기둥만 추출(없는 기둥은 제외). 입력을 변경하지 않는다."""
    return {
        key: saju_result[key]
        for key in ("year_pillar", "month_pillar", "day_pillar", "hour_pillar")
        if saju_result.get(key)
    }


def _hour_known(saju_result: dict, profile: dict) -> bool:
    """시각 신뢰 판정 — contrast.py 와 **같은 기준**.

    contrast.py:154-155 와 동일하게
      `hour_pillar_confidence == "exact"` 이고 시주가 실제로 있을 때만 신뢰한다.
    (noon=assumed, day_only=unknown 은 신뢰하지 않는다)
    """
    confidence = (
        (profile or {}).get("hour_pillar_confidence")
        or saju_result.get("hour_pillar_confidence")
        or "exact"
    )
    return confidence == "exact" and bool(saju_result.get("hour_pillar"))


def _strip_hour(saju_result: dict) -> dict:
    """시각이 신뢰할 수 없을 때 쓰는 **복사본**에서 시주 기여를 제거한다.

    - `ten_gods["hour_pillar"]` → None
    - `hour_pillar` → None
    원본 dict 는 절대 변경하지 않는다(얕은 복사 후 해당 키만 교체).
    """
    stripped = dict(saju_result)
    ten_gods = dict(saju_result.get("ten_gods") or {})
    if "hour_pillar" in ten_gods:
        ten_gods["hour_pillar"] = None
    stripped["ten_gods"] = ten_gods
    stripped["hour_pillar"] = None
    return stripped


def _jp_signal(pillars: dict) -> int:
    """JP_SEASON: 봄·가을=+1(J), 여름·겨울=-1(P), 土월=0(약함)."""
    month_branch = pillars.get("month_pillar", "")
    if len(month_branch) != 2:
        return 0
    branch = month_branch[1]
    if branch in _JP_SOIL:
        return 0
    if branch in _JP_SPRING_AUTUMN:
        return 1
    return -1


def _raw_scores(saju_result: dict, profile: dict) -> dict:
    """축별 원점수와 발동 신호 목록을 계산한다(sim5 raw_scores 이식).

    시각이 신뢰할 수 없으면(_hour_known False) **복사본**에서 시주를 제거한 뒤
    십성 집계·오행 분포를 계산한다(원본 불변). 득령은 월지 기반이므로 그대로 포함한다.

    Returns:
      {
        "ei": float, "sn": float, "tf": float,
        "signals": {"ei": [...], "sn": [...], "tf": [...], "jp": [...]},
        "hour_signals_excluded": bool,
      }
    """
    hour_known = _hour_known(saju_result, profile)
    source = saju_result if hour_known else _strip_hour(saju_result)

    pillars = _pillars(source)
    counts = count_ten_gods(source)
    groups = counts["groups"]
    detail = counts["counts"]
    dominant = set(analyze_element_distribution(pillars).get("dominant") or [])

    signals = {"ei": [], "sn": [], "tf": [], "jp": []}

    # --- E/I: contrast.py 를 호출만 한다(수정 금지) + 신호 목록 변환 ---
    ei_result = assess_contrast(profile)
    ei = ei_result["out_share"] - 0.5
    for item in ei_result.get("signals") or []:
        weight = item.get("weight") or 0
        if weight <= 0:
            continue  # 중립(가중치 0) 신호 제외
        direction = item.get("direction")
        signals["ei"].append({
            "id": item.get("id"),
            "side": "E" if direction == "outward" else "I",
            "weight": weight,
        })

    # --- S/N: SN_* 6개 (土/金/水 dominant 는 시주 의존 ⏱) ---
    s = n = 0.0
    if detail.get("TEN_GOD_INDIRECT_WEALTH"):
        s += 2
        signals["sn"].append({"id": "SN_WEALTH_REAL", "side": "S", "weight": 2})
    if "土" in dominant and hour_known:
        s += 2
        signals["sn"].append({"id": "SN_EARTH_GROUND", "side": "S", "weight": 2})
    if "金" in dominant and hour_known:
        s += 2
        signals["sn"].append({"id": "SN_METAL_EDGE", "side": "S", "weight": 2})
    if detail.get("TEN_GOD_DIRECT_RESOURCE"):
        n += 2
        signals["sn"].append({"id": "SN_DIRECT_RESOURCE", "side": "N", "weight": 2})
    if "水" in dominant and hour_known:
        n += 2
        signals["sn"].append({"id": "SN_WATER_FLOW", "side": "N", "weight": 2})
    if detail.get("TEN_GOD_INDIRECT_RESOURCE"):
        n += 3
        signals["sn"].append({"id": "SN_INDIRECT_RESOURCE", "side": "N", "weight": 3})
    sn = s - n

    # --- T/F ---
    t = f = 0.0
    if groups["관성"] >= 2:
        t += 2
        signals["tf"].append({"id": "TF_GWANSUNG_COUNT", "side": "T", "weight": 2})
    if groups["재성"] >= 2:
        t += 2
        signals["tf"].append({"id": "TF_JAESEONG_COUNT", "side": "T", "weight": 2})
    if groups["인성"] >= 2:
        f += 2
        signals["tf"].append({"id": "TF_INSUNG_COUNT", "side": "F", "weight": 2})
    if detail.get("TEN_GOD_EATING_GOD", 0) - detail.get("TEN_GOD_HURTING_OFFICER", 0) > 0:
        f += 1
        signals["tf"].append({"id": "TF_EATING_GT_HURTING", "side": "F", "weight": 1})
    if detail.get("TEN_GOD_EATING_GOD"):
        f += 3
        signals["tf"].append({"id": "TF_EATING_GOD", "side": "F", "weight": 3})
    yongsin_role = derive_useful_god(pillars).get("yongsin_role")
    if yongsin_role in ("식상", "인성"):
        f += 2
        signals["tf"].append({"id": "TF_YONGSIN_ROLE", "side": "F", "weight": 2})
    elif yongsin_role in ("관성", "재성"):
        t += 2
        signals["tf"].append({"id": "TF_YONGSIN_ROLE", "side": "T", "weight": 2})

    # 득령: 월지 기반 → **시각 미상이어도 포함**(문서 C-2/J-2/K-7)
    deuk = get_deukryeong(pillars)
    if deuk["role"] == "인성":
        f += 2
        signals["tf"].append({"id": "TF_WOLJI_SUPPORT", "side": "F", "weight": 2})
    elif deuk["role"] == "관성":
        t += 2
        signals["tf"].append({"id": "TF_WOLJI_SUPPORT", "side": "T", "weight": 2})

    # --- J/P ---
    js = _jp_signal(pillars)
    if js != 0:
        signals["jp"].append({
            "id": "JP_SEASON",
            "side": "J" if js == 1 else "P",
            "weight": 1,
        })

    return {
        "ei": ei,
        "sn": sn,
        "tf": t - f,
        "signals": signals,
        "hour_signals_excluded": not hour_known,
    }


def _classify(raw: float, base: float, lo: float, hi: float):
    """(방향, 거리). band 안이면 방향 0(애매), 거리 = |raw - base|."""
    if lo <= raw <= hi:
        return 0, abs(raw - base)
    return (1 if raw > base else -1), abs(raw - base)


def _top_signals(items: list, directions=("E", "S", "T", "J")) -> list:
    """가중치 내림차순·동률이면 신호 ID 순 → 상위 2개.

    `directions`(확정된 글자 쪽)에 해당하는 신호만 남긴다.
    두 글자 축은 양쪽(E,I / S,N / T,F / J,P)을 모두 넘기면 된다.
    해당 쪽 신호가 없으면 빈 리스트.
    """
    allowed = set(directions)
    filtered = [x for x in items if x["side"] in allowed]
    ordered = sorted(filtered, key=lambda x: (-x["weight"], x["id"]))
    return ordered[:2]


def assess_axes4(saju_result: dict, profile: dict) -> dict:
    """사주 4축 경향을 판정한다(사용자 입력 MBTI·대운·세운 미사용).

    Args:
      saju_result: `calculate_saju()` 반환 dict.
      profile: `build_semantic_profile(saju_result)` 결과(E/I 는 `assess_contrast` 가 사용).

    Returns:
      {
        "axes": {
          "ei": {"letters": ["E"] 또는 ["E","I"], "two_letter": bool,
                 "reason": "confirmed"|"ambiguous"|"weak",
                 "signals": [{"id","side","weight"} x 최대 2]},
          "sn": {...}, "tf": {...}, "jp": {...},
        },
        "display": "ENFJ" 또는 "ENFJ|ENFP",
        "hour_signals_excluded": bool,
      }

    판정 규칙(시뮬레이션 동일)
      - 각 축: raw > base → 앞쪽, raw < base → 뒤쪽, band 안 → 애매.
      - J/P: 계절 신호(봄·가을 J / 여름·겨울 P / 土월 약함=애매).
      - 애매·약함 후보가 2개 이상이면 거리(|raw-base|, J/P는 0) 최소 1개만 두 글자,
        나머지는 기준선 기준으로 확정. 후보가 1개면 그 축만 두 글자.
      - 확정 축의 signals 는 확정된 쪽 신호만, 두 글자 축은 양쪽 신호를 합쳐 상위 2개.
    """
    raw = _raw_scores(saju_result, profile)

    directions = {}
    distances = {}
    for axis in ("ei", "sn", "tf"):
        base = BASELINE[axis]["base"]
        lo, hi = BASELINE[axis]["band"]
        directions[axis], distances[axis] = _classify(raw[axis], base, lo, hi)

    js = _jp_signal(_pillars(saju_result))
    directions["jp"] = js
    distances["jp"] = 0.0 if js == 0 else abs(js)   # J/P 약함은 거리 0

    raw_values = {"ei": raw["ei"], "sn": raw["sn"], "tf": raw["tf"], "jp": js}
    base_values = {
        "ei": BASELINE["ei"]["base"],
        "sn": BASELINE["sn"]["base"],
        "tf": BASELINE["tf"]["base"],
        "jp": 0.0,
    }

    candidates = [axis for axis in _AXIS_ORDER if directions[axis] == 0]

    # 동점 처리: J/P 약함 우선(신호 없음 축을 확정하지 않기 위함).
    # 그 외 동점의 득령/해시 규칙은 G-10 미해소, 축 순서로 처리
    two_letter = []
    if len(candidates) >= 2:
        ordered = sorted(
            candidates,
            key=lambda a: (distances[a], 0 if a == "jp" else 1, _AXIS_ORDER.index(a)),
        )
        two_letter = [ordered[0]]
    elif len(candidates) == 1:
        two_letter = list(candidates)

    axes_out = {}
    for axis in _AXIS_ORDER:
        front, back = _AXIS_LETTERS[axis]
        direction = directions[axis]

        if axis in two_letter:
            letters = [front, back]
            two = True
            reason = "weak" if axis == "jp" else "ambiguous"
            side_filter = (front, back)
        elif direction == 0:
            # 후보였으나 밀린 축 → 기준선 기준 확정(두 글자 아님)
            letters = [front] if raw_values[axis] > base_values[axis] else [back]
            two = False
            reason = "confirmed"
            side_filter = tuple(letters)
        else:
            letters = [front] if direction == 1 else [back]
            two = False
            reason = "confirmed"
            side_filter = tuple(letters)

        axes_out[axis] = {
            "letters": letters,
            "two_letter": two,
            "reason": reason,
            "signals": _top_signals(raw["signals"][axis], side_filter),
        }

    # display: 두 글자 축은 최대 1개
    display = "".join(axes_out[axis]["letters"][0] for axis in _AXIS_ORDER)
    two_axes = [axis for axis in _AXIS_ORDER if axes_out[axis]["two_letter"]]
    if two_axes:
        alt_axis = two_axes[0]
        alt_letters = list(axes_out[alt_axis]["letters"])
        alt_letters.reverse()          # 두 번째 후보(뒤쪽) 조합
        alt = ""
        for axis in _AXIS_ORDER:
            if axis == alt_axis:
                alt += alt_letters[0]
            else:
                alt += axes_out[axis]["letters"][0]
        display = f"{display}|{alt}"

    return {
        "axes": axes_out,
        "display": display,
        "hour_signals_excluded": raw["hour_signals_excluded"],
    }
