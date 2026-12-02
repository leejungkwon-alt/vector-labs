# app/engine/tengod_counts.py
"""십성 개수 집계 · 득령 판정 — 순수 함수 모음.

이 모듈은 4축 MBTI 경향 판정(`docs/MBTI_4AXIS_SIGNAL_MAP.md` J-1/J-2)의
선행 계산을 담당한다. **아직 어디에도 연결되어 있지 않다**(호출부 없음).

두 함수 모두 순수 함수다.
- 입력 dict 만 사용하고 전역 상태·파일 I/O·네트워크를 쓰지 않는다.
- 원본 로직은 저장소 밖 검증 스크립트(`saju_4axis_sim4.py`)의
  `ten_god_counts` / `deukryeong` 를 그대로 옮긴 것이며, 새로 설계하지 않았다.
"""

from app.engine.elements import (
    BRANCH_HIDDEN_STEMS,
    ELEMENT_NAMES,
    STEM_TO_ELEMENT,
)

# ---- 십성 코드 → 계열(5종) ----
TEN_GOD_GROUPS = {
    "TEN_GOD_FRIEND": "비겁",
    "TEN_GOD_ROB_WEALTH": "비겁",
    "TEN_GOD_EATING_GOD": "식상",
    "TEN_GOD_HURTING_OFFICER": "식상",
    "TEN_GOD_DIRECT_WEALTH": "재성",
    "TEN_GOD_INDIRECT_WEALTH": "재성",
    "TEN_GOD_DIRECT_OFFICER": "관성",
    "TEN_GOD_SEVEN_KILLINGS": "관성",
    "TEN_GOD_DIRECT_RESOURCE": "인성",
    "TEN_GOD_INDIRECT_RESOURCE": "인성",
}

GROUP_NAMES = ("비겁", "식상", "재성", "관성", "인성")

_DAY_MASTER_CODE = "ROLE_DAY_MASTER"


def count_ten_gods(saju_result: dict) -> dict:
    """calculate_saju() 결과에서 십성 개수를 센다.

    집계 규칙(4축 문서 J-1):
      - **천간 + 지지 본기**만 센다. 장간(중기·여기)은 제외.
        (엔진의 `get_pillar_ten_gods` 가 이미 지지를 본기 1개로만 계산한다)
      - 일간 자신(`ROLE_DAY_MASTER`)은 세지 않는다.
      - 시주가 없거나 `None`(시각 미상)이면 시주 기여는 자동으로 빠진다
        (`ten_gods['hour_pillar'] is None` 이면 dict 가 아니라서 건너뛴다).

    Args:
      saju_result: `calculate_saju()` 반환 dict. `"ten_gods"` 키를 사용한다.

    Returns:
      {
        "counts": {<TEN_GOD_* 코드>: 개수, ...},   # 0건 코드는 미포함
        "groups": {"비겁": n, "식상": n, "재성": n, "관성": n, "인성": n},
        "total": int,                              # 계산된 글자 수(일간 제외)
      }
    """
    counts: dict[str, int] = {}

    ten_gods = saju_result.get("ten_gods") or {}
    for pillar_value in ten_gods.values():
        # hour_pillar 이 None 이면 dict 가 아니다 → 자동 제외
        if not isinstance(pillar_value, dict):
            continue
        for code in pillar_value.values():
            if code and code != _DAY_MASTER_CODE:
                counts[code] = counts.get(code, 0) + 1

    groups = {name: 0 for name in GROUP_NAMES}
    for code, n in counts.items():
        group = TEN_GOD_GROUPS.get(code)
        if group:
            groups[group] += n

    return {
        "counts": counts,
        "groups": groups,
        "total": sum(counts.values()),
    }


def get_deukryeong(pillars: dict) -> dict:
    """득령(得令) 판정 — 월지 정기(본기)와 일간의 **오행 관계를 5가지로 정확히** 구분한다.

    시주와 무관하다(월지 기반). 오행 번호는 `ELEMENT_NAMES` 순서(木0 火1 土2 金3 水4)를 쓰며,
    `dm`=일간 오행 번호, `tg`=월지 정기(장간 첫 글자) 오행 번호다. 아래 순서로 검사한다.

      같음               → role "비겁"   (support)
      (tg+1)%5 == dm     → role "인성"   (support)   # 월지가 일간을 生
      (dm+1)%5 == tg     → role "식상"   (oppose)    # 일간이 월지를 生
      (dm+2)%5 == tg     → role "재성"   (oppose)    # 일간이 월지를 剋
      (tg+2)%5 == dm     → role "관성"   (oppose)    # 월지가 일간을 剋

    이전 버전(1단계 최초 구현)은 `(dm_i+1)%5 == tg_i` 조건 하나로 **식을 관성으로 오분류**하고
    재성·식상을 "기타"로 뭉갰다(검증: 1007건 중 621건 불일치). 이번 버전에서 5분류로 정정했고
    "기타"는 삭제했다.

    Args:
      pillars: {"year_pillar": "甲寅", "month_pillar": "丙寅",
                "day_pillar": "丙申", "hour_pillar": "庚寅"} 형태(시주 없어도 됨)

    Returns:
      {
        "relation_kind": "support" | "oppose" | None,   # 월지 정기가 없거나 판정 불가면 None
        "role": "비겁" | "인성" | "식상" | "재성" | "관성" | None,
        "month_main_element": "木" | "火" | "土" | "金" | "水" | None,
      }
    """
    month_pillar = pillars.get("month_pillar") or ""
    day_pillar = pillars.get("day_pillar") or ""
    if len(month_pillar) != 2 or len(day_pillar) != 2:
        return {"relation_kind": None, "role": None, "month_main_element": None}

    day_elem = STEM_TO_ELEMENT.get(day_pillar[0])
    hidden = BRANCH_HIDDEN_STEMS.get(month_pillar[1], [])
    if not hidden or day_elem is None:
        return {"relation_kind": None, "role": None, "month_main_element": None}

    main_stem = hidden[0]
    month_elem = STEM_TO_ELEMENT.get(main_stem)
    if month_elem is None:
        return {"relation_kind": None, "role": None, "month_main_element": None}

    dm = ELEMENT_NAMES.index(day_elem)
    tg = ELEMENT_NAMES.index(month_elem)

    if tg == dm:
        kind, role = "support", "비겁"
    elif (tg + 1) % 5 == dm:
        kind, role = "support", "인성"
    elif (dm + 1) % 5 == tg:
        kind, role = "oppose", "식상"
    elif (dm + 2) % 5 == tg:
        kind, role = "oppose", "재성"
    elif (tg + 2) % 5 == dm:
        kind, role = "oppose", "관성"
    else:  # 오행 5종 완전 순회에서는 도달 불가(방어용)
        return {"relation_kind": None, "role": None, "month_main_element": month_elem}

    return {
        "relation_kind": kind,
        "role": role,
        "month_main_element": month_elem,
    }
