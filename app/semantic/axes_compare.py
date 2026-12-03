# app/semantic/axes_compare.py
"""사용자 MBTI ↔ 사주 4축 대조 — 순수 함수.

이 모듈은 **비교만** 담당한다. 판정(`app/semantic/axes4.py`)이나 콘텐츠(섹션)에는
연결되어 있지 않으며, **사용자 MBTI 는 axes4 판정에 전달하지 않는다**(오직 대조에만 쓴다).

원칙
- 순수 함수: 입력 dict 를 읽기만 하고 변경하지 않는다.
- 사주 4축 결과(`assess_axes4` 반환)는 그대로 받아서 쓰고, 다시 계산하지 않는다.

핵심 규칙 (2026-12-02 확정)
- **두 글자 축(two_letter=True)은 개수에 넣지 않는다(결정 2).**
  후보가 2개인 축은 사용자 글자와 무관하게 status = "open" 으로 두고,
  일치/불일치 개수(sure_count, sure_match_count, differ_count, bucket)에서 **제외**한다.
  (개수는 "확실하게 판정된 축"만 세야 자동 일치가 섞이지 않는다)
- **사용자 MBTI 는 axes4 판정에 전달하지 않는다** — 이 모듈은 이미 나온 판정 결과를
  읽기만 한다.
"""

import re

_AXIS_ORDER = ("ei", "sn", "tf", "jp")
# \A ... \Z 로 문자열 전체를 고정한다(\n 포함 입력도 거부).
_MBTI_PATTERN = re.compile(r"\A[EI][NS][TF][JP]\Z")


def _bucket_from_differ_count(differ_count: int, sure_count: int):
    """불일치 개수 → 버킷 이름. sure_count 가 0이면 비교할 축이 없으므로 None.

      differ == 0        → "none"
      differ == 1        → "one"
      differ == 2        → "two"
      differ >= 3        → "three_plus"
    """
    if sure_count == 0:
        return None
    if differ_count <= 0:
        return "none"
    if differ_count == 1:
        return "one"
    if differ_count == 2:
        return "two"
    return "three_plus"


def compare_axes(user_mbti: str, axes4_result: dict) -> dict | None:
    """사용자 MBTI 4글자와 사주 4축 결과를 축별로 대조한다.

    Args:
      user_mbti: 사용자가 직접 입력한 MBTI 4글자.
        **정확히 4글자 대문자 [EI][NS][TF][JP] 만 허용**한다(`fullmatch` / `\\A..\\Z`).
        소문자·공백·개행(`\\n`, `\\r\\n`, `\\t`) 포함·그 외 형식은 모두 None.
        정규화(strip/upper)하지 않는다.
      axes4_result: `assess_axes4(saju_result, profile)` 반환 dict.
        `None` 이거나 "axes" 키/4축(ei,sn,tf,jp)이 없거나 letters 가 비어 있으면 None.

    Returns:
      입력이 형식에 맞지 않으면 **None**.
      정상이면:
      {
        "axes": [
          {"axis","user_letter","saju_letters","two_letter","reason","status"} x 4  # 순서 ei,sn,tf,jp
        ],
        "sure_count": int,        # status 가 match/differ 인 축 수 (= two_letter False 인 축 수)
        "sure_match_count": int,  # status == "match" 인 축 수
        "differ_count": int,      # status == "differ" 인 축 수
        "bucket": "none"|"one"|"two"|"three_plus"|None,  # differ_count 기준, sure_count==0 이면 None
        "open_axes": [str, ...],  # status == "open" 인 축 이름
        "user_mbti": str,         # 입력값 그대로
      }

    대조 규칙
      - 후보 글자가 1개(two_letter False): 사용자 글자와 같으면 "match", 다르면 "differ".
      - 후보 글자가 2개(two_letter True): 사용자 글자와 무관하게 **"open"**
        → 개수(sure_count/sure_match_count/differ_count/bucket)에 **포함하지 않는다**.
      - `bucket` 은 **불일치(differ) 개수** 기준이다("none"이면 전부 일치).
    """
    if not isinstance(user_mbti, str):
        return None
    # 지시: 소문자·공백·개행 포함 입력은 None. 정규화하지 않는다. fullmatch 로 전체 일치 검사.
    if not _MBTI_PATTERN.fullmatch(user_mbti):
        return None

    # axes4_result 구조 검증: None / axes 키 없음 / 4축 누락 / letters 빈 값 → None
    if not isinstance(axes4_result, dict):
        return None
    axes_payload = axes4_result.get("axes")
    if not isinstance(axes_payload, dict):
        return None
    for axis in _AXIS_ORDER:
        payload = axes_payload.get(axis)
        if not isinstance(payload, dict):
            return None
        letters = payload.get("letters")
        if not isinstance(letters, list) or not letters:
            return None

    axes_out = []
    sure_count = 0
    sure_match_count = 0
    differ_count = 0
    open_axes = []

    for index, axis in enumerate(_AXIS_ORDER):
        payload = axes_payload.get(axis) or {}
        saju_letters = list(payload.get("letters") or [])
        two_letter = bool(payload.get("two_letter"))
        reason = payload.get("reason")
        user_letter = user_mbti[index]

        if two_letter:
            # 결정 2: 두 글자 축은 개수에 넣지 않는다.
            status = "open"
            open_axes.append(axis)
        else:
            status = "match" if user_letter in saju_letters else "differ"
            sure_count += 1
            if status == "match":
                sure_match_count += 1
            else:
                differ_count += 1

        axes_out.append({
            "axis": axis,
            "user_letter": user_letter,
            "saju_letters": saju_letters,
            "two_letter": two_letter,
            "reason": reason,
            "status": status,
        })

    return {
        "axes": axes_out,
        "sure_count": sure_count,
        "sure_match_count": sure_match_count,
        "differ_count": differ_count,
        "bucket": _bucket_from_differ_count(differ_count, sure_count),
        "open_axes": open_axes,
        "user_mbti": user_mbti,
    }
