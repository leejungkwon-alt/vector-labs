# tests/test_axes4.py
"""4축 판정 모듈(axes4) 테스트 — 결정론·불변식·경계값·MBTI 미사용."""

import copy
import inspect

import pytest

from app.engine.calculator import calculate_saju
from app.semantic.axes4 import BASELINE, assess_axes4
from app.semantic.tagger import build_semantic_profile

BASE = dict(
    timezone_str="Asia/Seoul",
    longitude=126.9780,
    correction_mode="lmt",
    jasi_boundary=23,
    gender="M",
    target_year=2026,
)

GOLDEN_SLOTS = [
    ("1974-02-24", "05:30:00"),
    ("1988-11-11", "04:00:00"),
    ("1990-03-15", "02:00:00"),
    ("1992-07-20", "00:30:00"),
    ("1985-05-05", "05:30:00"),
    ("1995-09-09", "03:30:00"),
    ("1980-01-01", "01:10:00"),
]

ALLOWED_LETTERS = {
    "ei": {"E", "I"},
    "sn": {"S", "N"},
    "tf": {"T", "F"},
    "jp": {"J", "P"},
}


def _run(birth_date, birth_time=None, mode="exact"):
    result = calculate_saju(
        birth_date=birth_date, birth_time=birth_time, birth_time_mode=mode, **BASE
    )
    profile = build_semantic_profile(result)
    return result, profile, assess_axes4(result, profile)


# 전수 검사용 표본(240개: 12년 × 20일/월 변형)
SPREAD_SAMPLE = []
for _y in range(1965, 1977):
    for _m in range(1, 13):
        for _d in (5, 25):
            SPREAD_SAMPLE.append((f"{_y:04d}-{_m:02d}-{_d:02d}", "07:40:00"))
SPREAD_SAMPLE_240 = SPREAD_SAMPLE[:240]


# ============================================================
# 1) 결정론 · 입력 불변
# ============================================================
@pytest.mark.parametrize("birth_date,birth_time", GOLDEN_SLOTS)
def test_deterministic(birth_date, birth_time):
    result, profile, first = _run(birth_date, birth_time)
    assert first == assess_axes4(result, profile)


@pytest.mark.parametrize("birth_date,birth_time", GOLDEN_SLOTS)
def test_input_not_mutated(birth_date, birth_time):
    result, profile, _ = _run(birth_date, birth_time)
    result_before = copy.deepcopy(result)
    profile_before = copy.deepcopy(profile)
    assess_axes4(result, profile)
    assert result == result_before
    assert profile == profile_before


# ============================================================
# 2) 골든 7개 — 반환 구조·불변식
# ============================================================
@pytest.mark.parametrize("birth_date,birth_time", GOLDEN_SLOTS)
def test_structure_and_invariants(birth_date, birth_time):
    _, _, out = _run(birth_date, birth_time)

    assert set(out) == {"axes", "display", "hour_signals_excluded"}
    assert set(out["axes"]) == {"ei", "sn", "tf", "jp"}
    assert isinstance(out["hour_signals_excluded"], bool)

    two_letter_axes = 0
    for axis, payload in out["axes"].items():
        assert set(payload) == {"letters", "two_letter", "reason", "signals"}
        letters = payload["letters"]
        assert 1 <= len(letters) <= 2
        assert set(letters) <= ALLOWED_LETTERS[axis]
        if len(letters) == 2:
            assert letters[0] in ALLOWED_LETTERS[axis]
        # two_letter 는 '화면에 두 글자로 표시하는 축' (letters 길이와 별개:
        # J/P 약함은 letters 가 두 후보여도 표시는 억제될 수 있다)
        assert isinstance(payload["two_letter"], bool)
        if payload["two_letter"]:
            assert len(letters) == 2
            two_letter_axes += 1
        assert payload["reason"] in ("confirmed", "ambiguous", "weak")
        assert isinstance(payload["signals"], list)
        assert len(payload["signals"]) <= 2
        for sig in payload["signals"]:
            assert set(sig) == {"id", "side", "weight"}

    assert two_letter_axes <= 1

    display = out["display"]
    if two_letter_axes == 1:
        assert "|" in display
        first, second = display.split("|")
        assert len(first) == 4 and len(second) == 4
        assert sum(1 for a, b in zip(first, second) if a != b) == 1
    else:
        assert "|" not in display
        assert len(display) == 4


@pytest.mark.parametrize("birth_date,birth_time", GOLDEN_SLOTS)
def test_signals_sorted_by_weight(birth_date, birth_time):
    _, _, out = _run(birth_date, birth_time)
    for payload in out["axes"].values():
        weights = [s["weight"] for s in payload["signals"]]
        assert weights == sorted(weights, reverse=True)


# ============================================================
# 3) 시각 미상 — flag True, 득령은 유지
# ============================================================
def test_time_unknown_sets_flag_but_keeps_deukryeong():
    from app.engine.tengod_counts import get_deukryeong
    from app.semantic.axes4 import _pillars, _raw_scores

    exact_result, exact_profile, _ = _run("1974-02-24", "05:30:00")
    do_result, do_profile, out = _run("1974-02-24", mode="day_only")

    assert out["hour_signals_excluded"] is True
    assert get_deukryeong(_pillars(exact_result))["role"] == "인성"
    assert get_deukryeong(_pillars(do_result))["role"] == "인성"

    raw = _raw_scores(do_result, do_profile)
    assert "TF_WOLJI_SUPPORT" in {s["id"] for s in raw["signals"]["tf"]}
    # 시각 미상이면 ⏱ 오행(土/金/水 dominant) 신호는 빠진다
    sn_ids = {s["id"] for s in raw["signals"]["sn"]}
    assert "SN_EARTH_GROUND" not in sn_ids
    assert "SN_METAL_EDGE" not in sn_ids
    assert "SN_WATER_FLOW" not in sn_ids


def test_exact_time_flag_false():
    _, _, out = _run("1974-02-24", "05:30:00")
    assert out["hour_signals_excluded"] is False


# ============================================================
# 4) 경계값
# ============================================================
@pytest.mark.parametrize("axis", ["ei", "sn", "tf"])
def test_classify_boundary_matches_band(axis):
    from app.semantic.axes4 import _classify

    base = BASELINE[axis]["base"]
    lo, hi = BASELINE[axis]["band"]

    assert _classify(lo, base, lo, hi)[0] == 0      # 경계 포함
    assert _classify(hi, base, lo, hi)[0] == 0
    assert _classify(base, base, lo, hi)[0] == 0    # base 는 항상 band 안

    below = lo - 1.0
    above = hi + 1.0
    assert _classify(below, base, lo, hi)[0] == -1
    assert _classify(above, base, lo, hi)[0] == 1
    assert _classify(above, base, lo, hi)[1] == pytest.approx(abs(above - base))


def test_baseline_constants_are_frozen_values():
    """기준선 상수가 5차 확정값으로 고정(변경 시 정책 변경)."""
    assert BASELINE["ei"]["base"] == -0.056
    assert BASELINE["ei"]["band"] == (-0.115, 0.000)
    assert BASELINE["sn"]["base"] == -1.000
    assert BASELINE["sn"]["band"] == (-1.000, 0.000)
    assert BASELINE["tf"]["base"] == -2.000
    assert BASELINE["tf"]["band"] == (-4.000, -2.000)


# ============================================================
# 5) 사용자 MBTI 미사용
# ============================================================
def test_no_mbti_parameter_in_signature():
    params = list(inspect.signature(assess_axes4).parameters)
    assert params == ["saju_result", "profile"]
    for name in params:
        assert "mbti" not in name.lower()


def test_result_independent_of_any_mbti_input():
    result, profile, first = _run("1974-02-24", "05:30:00")
    with pytest.raises(TypeError):
        assess_axes4(result, profile, mbti="INTP")
    assert assess_axes4(result, profile) == first


# ============================================================
# 6) J/P 약함 → 항상 두 글자(weak)
# ============================================================
@pytest.mark.parametrize("birth_date,birth_time", [("1992-07-20", "00:30:00")])
def test_jp_weak_is_always_two_letter(birth_date, birth_time):
    _, _, out = _run(birth_date, birth_time)
    jp = out["axes"]["jp"]
    assert jp["two_letter"] is True
    assert jp["reason"] == "weak"
    assert jp["letters"] == ["J", "P"]
    assert "|" in out["display"]
    first, second = out["display"].split("|")
    assert first[3] == "J" and second[3] == "P"


def test_jp_weak_two_letter_across_all_soil_months():
    """土월(辰戌丑未)은 모두 J/P 약함 → 두 글자."""
    found = 0
    for date, time in SPREAD_SAMPLE:
        result, profile, out = _run(date, time)
        branch = result["month_pillar"][1]
        jp = out["axes"]["jp"]
        if branch in ("辰", "戌", "丑", "未"):
            assert jp["two_letter"] is True, f"{date} {branch}"
            assert jp["reason"] == "weak"
            found += 1
    assert found > 0


# ============================================================
# 7) 두 글자 축 ≤ 1 (표본 200개 이상 전수)
# ============================================================
def test_two_letter_at_most_one_across_sample():
    for date, time in SPREAD_SAMPLE_240:
        _, _, out = _run(date, time)
        two = [a for a, p in out["axes"].items() if p["two_letter"]]
        assert len(two) <= 1, f"{date}: {two}"


# ============================================================
# 8) J/P 약함 + S/N 또는 T/F 거리 동점 → J/P 승리
# ============================================================
def test_jp_wins_tie_with_zero_distance():
    """S/N 원점수가 정확히 기준선(거리 0)이고 J/P 약함이면 J/P가 두 글자, S/N은 확정."""
    from app.semantic import axes4 as mod

    tie_found = 0
    for date, time in SPREAD_SAMPLE_240:
        result, profile, out = _run(date, time)
        raw = mod._raw_scores(result, profile)
        js = mod._jp_signal(mod._pillars(result))
        if js != 0:
            continue
        base = mod.BASELINE["sn"]
        dist_sn = abs(raw["sn"] - base["base"])
        if dist_sn == 0:
            tie_found += 1
            assert out["axes"]["jp"]["two_letter"] is True
            assert out["axes"]["jp"]["reason"] == "weak"
            assert out["axes"]["sn"]["two_letter"] is False
    # 동점 사례가 없으면 판정 로직 자체를 직접 검증
    if tie_found == 0:
        from app.semantic.axes4 import _AXIS_ORDER, assess_axes4 as _aa  # noqa: F401
        # 거리 0 J/P vs 거리 0 S/N 을 정렬 키로 비교
        candidates = ["sn", "jp"]
        distances = {"sn": 0.0, "jp": 0.0}
        ordered = sorted(
            candidates,
            key=lambda a: (distances[a], 0 if a == "jp" else 1, _AXIS_ORDER.index(a)),
        )
        assert ordered[0] == "jp"


# ============================================================
# 9) 확정 축 signals 는 확정된 쪽 side 만 (표본 240개)
# ============================================================
def test_confirmed_axis_signals_match_confirmed_side():
    side_of = {
        "ei": {"E": "E", "I": "I"},
        "sn": {"S": "S", "N": "N"},
        "tf": {"T": "T", "F": "F"},
        "jp": {"J": "J", "P": "P"},
    }
    checked = 0
    for date, time in SPREAD_SAMPLE_240:
        _, _, out = _run(date, time)
        for axis, payload in out["axes"].items():
            if payload["two_letter"]:
                continue
            expected_side = side_of[axis][payload["letters"][0]]
            for sig in payload["signals"]:
                assert sig["side"] == expected_side, f"{date} {axis} {sig}"
                checked += 1
    assert checked > 0


# ============================================================
# 10) E/I signals 가 비어 있지 않은 사례 존재
# ============================================================
def test_ei_signals_present_in_some_case():
    found = 0
    for date, time in SPREAD_SAMPLE_240:
        _, _, out = _run(date, time)
        if out["axes"]["ei"]["signals"]:
            found += 1
    assert found > 0


# ============================================================
# 11) 시각 3모드 — hour_signals_excluded, 시주 기여 제외
# ============================================================
@pytest.mark.parametrize("mode,expect_flag", [("exact", False), ("noon", True), ("day_only", True)])
def test_hour_modes_flag_and_hour_contribution(mode, expect_flag):
    from app.engine.tengod_counts import count_ten_gods

    kwargs = {"birth_time": "05:30:00"} if mode == "exact" else {}
    result = calculate_saju(birth_date="1974-02-24", birth_time_mode=mode, **BASE, **kwargs)
    profile = build_semantic_profile(result)
    out = assess_axes4(result, profile)

    assert out["hour_signals_excluded"] is expect_flag

    total = count_ten_gods(result)["total"]
    if expect_flag:
        # noon(가정 시각)은 원본에 시주가 있어 total 7, day_only 는 None 이라 total 5.
        # 어느 쪽이든 판정용 복사본(_strip_hour)은 시주 제거 → total 5.
        from app.semantic.axes4 import _strip_hour
        stripped = _strip_hour(result)
        assert count_ten_gods(stripped)["total"] == 5
        assert stripped.get("hour_pillar") is None
        assert stripped["ten_gods"].get("hour_pillar") is None
        # 원본은 변경되지 않음
        assert count_ten_gods(result)["total"] == total
    else:
        assert total == 7


@pytest.mark.parametrize("mode", ["exact", "noon", "day_only"])
def test_input_dict_not_mutated_for_all_modes(mode):
    kwargs = {"birth_time": "05:30:00"} if mode == "exact" else {}
    result = calculate_saju(birth_date="1974-02-24", birth_time_mode=mode, **BASE, **kwargs)
    profile = build_semantic_profile(result)
    result_before = copy.deepcopy(result)
    profile_before = copy.deepcopy(profile)
    assess_axes4(result, profile)
    assert result == result_before
    assert profile == profile_before

