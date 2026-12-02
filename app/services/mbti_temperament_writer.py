# app/services/mbti_temperament_writer.py
"""사주 기반 예상 기질(mbti_temperament) 섹션 조립.

4축 판정(`app/semantic/axes4.py`)만 사용한다.
**사용자 입력 MBTI 는 이 섹션 생성에 쓰지 않는다**(함수 인자에도 없다).

정책(2026-12-02): 4글자 예상 기질 표시 허용. 애매 축은 최대 1개만 2글자.
문형 고정: "사주 기반 예상 기질은 ...에 가까워요 (재미로 보는 해석)"
"""

from app.semantic.axes4 import assess_axes4
from app.services.content.loader import load_pack

_AXIS_ORDER = ("ei", "sn", "tf", "jp")


def _lookup_evidence(pack: dict, axis: str, signals: list) -> list:
    """axes4 가 준 (id, side) 목록을 팩 문구로 바꾼다.

    - E/I: 신호 ID 그대로 키
    - J/P: `JP_SEASON_J` / `JP_SEASON_P` 처럼 side 접미사
    - T/F: `TF_YONGSIN_ROLE_T`·`TF_WOLJI_SUPPORT_T` 등 side 충돌 가능 신호는
      `{ID}_{SIDE}` 키를 먼저 찾고, 없으면 `{ID}` 키를 쓴다.
    """
    evidence_pack = (pack.get("EVIDENCE") or {}).get(axis) or {}
    texts = []
    for sig in signals:
        sig_id = sig.get("id")
        side = sig.get("side")
        text = None
        if axis == "jp":
            text = evidence_pack.get(f"{sig_id}_{side}")
        else:
            text = evidence_pack.get(f"{sig_id}_{side}") or evidence_pack.get(sig_id)
        if text:
            texts.append(text)
    return texts


def write_mbti_temperament_section(saju_result: dict, profile: dict, lang: str = "en") -> dict:
    """4축 예상 기질 섹션을 만든다.

    Args:
      saju_result: `calculate_saju()` 반환 dict.
      profile: `build_semantic_profile(saju_result)` 결과.
      lang: 언어 코드(팩 조회).

    Returns:
      {
        "id": "mbti_temperament",
        "title": str,
        "display": "ENFJ" | "ENFJ|ENFP",
        "types": [str] 또는 [str, str],
        "headline": str,
        "axes": [ {"axis","letters","two_letter","reason","title","line","evidence"} x 4 ],
        "disclaimer": str,
        "hour_signals_excluded": bool,
        "hourly_notice": str  # 시각 미상일 때만, 아니면 ""
      }

    판정은 `assess_axes4` 만 사용한다(입력 MBTI 미사용·대운/세운 미사용).
    """
    pack = load_pack(lang, "mbti_temperament")
    verdict = assess_axes4(saju_result, profile)

    types = [part for part in verdict["display"].split("|")]
    headline_tpl = (pack.get("HEADLINE") or {})
    if len(types) == 2:
        headline = headline_tpl.get("pair", "").format(a=types[0], b=types[1])
    else:
        headline = headline_tpl.get("single", "").format(type=types[0])
    note = pack.get("HEADLINE_NOTE", "")
    if note:
        headline = f"{headline} {note}"

    axis_titles = pack.get("AXIS_TITLES") or {}
    axis_lines = pack.get("AXIS_LINES") or {}

    axes_out = []
    for axis in _AXIS_ORDER:
        payload = verdict["axes"][axis]
        letters = list(payload["letters"])
        two_letter = bool(payload["two_letter"])
        # 두 글자 축은 "EI"/"SN"/"TF"/"JP" 키(J/P 약함 포함)로 라인 조회
        line_key = ("".join(letters) if two_letter else letters[0])
        line = (axis_lines.get(axis) or {}).get(line_key, "")

        axes_out.append({
            "axis": axis,
            "letters": letters,
            "two_letter": two_letter,
            "reason": payload["reason"],
            "title": axis_titles.get(axis, ""),
            "line": line,
            "evidence": _lookup_evidence(pack, axis, payload["signals"]),
        })

    hour_excluded = bool(verdict["hour_signals_excluded"])
    hourly_notice = ""
    if hour_excluded:
        # 기존 팩의 시각 미상 안내 문구를 재사용한다.
        try:
            hourly_notice = load_pack(lang, "mbti_contrast").get("HOURLY_NOTICE", "")
        except KeyError:
            hourly_notice = ""

    return {
        "id": "mbti_temperament",
        "title": pack.get("TITLE", ""),
        "display": verdict["display"],
        "types": types,
        "headline": headline,
        "axes": axes_out,
        "disclaimer": pack.get("DISCLAIMER", ""),
        "hour_signals_excluded": hour_excluded,
        "hourly_notice": hourly_notice,
    }
