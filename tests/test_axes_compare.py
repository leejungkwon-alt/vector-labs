# tests/test_axes_compare.py
"""사용자 MBTI ↔ 사주 4축 대조(axes_compare) 테스트.

2026-12-02 구조 변경 반영:
- 두 글자 축은 사용자 글자와 무관하게 status "open" → 개수에서 제외(결정 2)
- 반환 필드: axes / sure_count / sure_match_count / differ_count / bucket / open_axes / user_mbti
"""

import copy

import pytest

from app.engine.calculator import calculate_saju
from app.semantic.axes4 import assess_axes4
from app.semantic.axes_compare import compare_axes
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

ALL_MBTI = [
    e + s + t + j
    for e in "EI"
    for s in "SN"
    for t in "TF"
    for j in "JP"
]

RESULT_KEYS = {
    "axes", "sure_count", "sure_match_count", "differ_count",
    "bucket", "open_axes", "user_mbti",
}


def _fake(letters_map, reasons=None):
    """손으로 만든 axes4 결과 dict (letters 길이 2면 two_letter True)."""
    reasons = reasons or {}
    axes = {}
    for axis in ("ei", "sn", "tf", "jp"):
        letters = letters_map[axis]
        axes[axis] = {
            "letters": list(letters),
            "two_letter": len(letters) == 2,
            "reason": reasons.get(axis, "confirmed"),
            "signals": [],
        }
    display = "".join(letters_map[a][0] for a in ("ei", "sn", "tf", "jp"))
    return {"axes": axes, "display": display, "hour_signals_excluded": False}


def _fake_all_single():
    return _fake({"ei": "E", "sn": "N", "tf": "F", "jp": "J"})


# ============================================================
# 1) 형식 오류 → None
# ============================================================
@pytest.mark.parametrize("bad", [
    None, "", "   ", "INF", "INFJX", "XXXX", "1234", "ENFP1", "ABCD", 1234, [], {},
    "enfj", "Enfj", "ENFJ ", " ENFJ", "EN FJ", "eNfJ",
    # 2026-12-02: fullmatch 로 변경 → 개행/탭 포함도 None
    "ENFJ\n", "ENFJ\r\n", "\nENFJ", "ENFJ\t", "\tENFJ", "ENFJ\r",
])
def test_invalid_format_returns_none(bad):
    assert compare_axes(bad, _fake_all_single()) is None


def test_uppercase_is_accepted_as_is():
    result = compare_axes("ENFJ", _fake_all_single())
    assert result is not None
    assert result["user_mbti"] == "ENFJ"
    assert result["sure_count"] == 4
    assert result["sure_match_count"] == 4
    assert result["differ_count"] == 0
    assert result["bucket"] == "none"


@pytest.mark.parametrize("bad_axes4", [
    None,
    {},
    [],
    {"display": "ENFJ"},
    {"axes": None},
    {"axes": {}},
    {"axes": {"ei": {"letters": ["E"]}, "sn": {"letters": ["N"]}, "tf": {"letters": ["F"]}}},
    {"axes": {"ei": {"letters": []}, "sn": {"letters": ["N"]}, "tf": {"letters": ["F"]}, "jp": {"letters": ["J"]}}},
    {"axes": {"ei": {"letters": None}, "sn": {"letters": ["N"]}, "tf": {"letters": ["F"]}, "jp": {"letters": ["J"]}}},
])
def test_invalid_axes4_result_returns_none(bad_axes4):
    assert compare_axes("ENFJ", bad_axes4) is None


# ============================================================
# 2) 두 글자 축은 항상 "open" → 개수에서 제외 (결정 2)
# ============================================================
@pytest.mark.parametrize("user", ["ENFJ", "ESFJ", "ISFJ", "ESTJ"])
def test_two_letter_axis_always_open_regardless_of_user_letter(user):
    """후보가 2개인 축은 사용자 글자가 후보에 있든 없든 status 는 "open"."""
    fake = _fake({"ei": ["E", "I"], "sn": "N", "tf": "F", "jp": "J"},
                 reasons={"ei": "ambiguous"})
    out = compare_axes(user, fake)
    ei = out["axes"][0]
    assert ei["two_letter"] is True
    assert ei["status"] == "open"
    assert out["open_axes"] == ["ei"]
    assert out["sure_count"] == 3          # ei 제외
    assert out["sure_match_count"] + out["differ_count"] == out["sure_count"]


def test_open_mixed_candidates_both_counted_as_open():
    fake = _fake({"ei": ["E", "I"], "sn": ["S", "N"], "tf": "F", "jp": "J"},
                 reasons={"ei": "ambiguous", "sn": "ambiguous"})
    out = compare_axes("ENFJ", fake)
    assert out["open_axes"] == ["ei", "sn"]
    assert out["sure_count"] == 2
    assert all(a["status"] == "open" for a in out["axes"] if a["two_letter"])


def test_open_axes_excluded_from_bucket():
    """두 글자 축이 불일치여도 differ_count 에 들어가지 않는다."""
    fake = _fake({"ei": ["E", "I"], "sn": "N", "tf": "F", "jp": "J"},
                 reasons={"ei": "ambiguous"})
    # ISTJ: ei open, sn(I vs N) differ, tf(J vs F)... 실제로는 tf T vs F differ
    out = compare_axes("ISTJ", fake)
    assert out["axes"][0]["status"] == "open"       # ei
    assert out["differ_count"] == out["sure_count"] - out["sure_match_count"]
    assert out["open_axes"] == ["ei"]


@pytest.mark.parametrize("pair", [
    ("ENFJ", "INFJ"),   # ei 후보 [E,I] 안에서 사용자 E/I 를 바꿈
    ("ENFP", "INFP"),   # 같은 이유(다른 골든 축 조합)
    ("ENTJ", "INTJ"),
])
def test_open_axis_user_letter_does_not_change_counts(pair):
    """두 글자 축에서 사용자 글자를 바꿔도 differ_count / bucket 이 변하지 않는다."""
    user_a, user_b = pair
    fake = _fake({"ei": ["E", "I"], "sn": "N", "tf": "F", "jp": "J"},
                 reasons={"ei": "ambiguous"})
    a = compare_axes(user_a, fake)
    b = compare_axes(user_b, fake)
    assert a["differ_count"] == b["differ_count"]
    assert a["bucket"] == b["bucket"]
    assert a["sure_count"] == b["sure_count"]
    assert a["sure_match_count"] == b["sure_match_count"]



# ============================================================
# 3) bucket 경계 (differ_count 기준, sure_count 4와 3)
# ============================================================
@pytest.mark.parametrize("user,expected_differ,expected_bucket", [
    ("ENFJ", 0, "none"),
    ("ENTJ", 1, "one"),
    ("ESTJ", 2, "two"),
    ("ISTJ", 3, "three_plus"),
    ("ISTP", 4, "three_plus"),
])
def test_bucket_boundaries_sure_count_4(user, expected_differ, expected_bucket):
    out = compare_axes(user, _fake_all_single())
    assert out["sure_count"] == 4
    assert out["differ_count"] == expected_differ
    assert out["bucket"] == expected_bucket


@pytest.mark.parametrize("user,expected_differ,expected_bucket,sure_count", [
    ("ENFJ", 0, "none", 3),
    ("ESFJ", 1, "one", 3),
    ("ESTJ", 2, "two", 3),
    # ISTJ: sn(S vs N) differ + tf(T vs F) differ = 2 (ei 는 open)
    ("ISTJ", 2, "two", 3),
    # IFTJ 는 유효 형식이 아니므로, differ 3 은 한 글자 fake 로 별도 검증(아래 테스트)
])
def test_bucket_boundaries_sure_count_3(user, expected_differ, expected_bucket, sure_count):
    """ei 가 두 글자(open) → sure_count 3 에서도 bucket 경계 동작 확인."""
    fake = _fake({"ei": ["E", "I"], "sn": "N", "tf": "F", "jp": "J"},
                 reasons={"ei": "ambiguous"})
    out = compare_axes(user, fake)
    assert out["sure_count"] == sure_count
    assert out["differ_count"] == expected_differ
    assert out["bucket"] == expected_bucket


def test_bucket_three_plus_when_sure_count_3():
    """sure_count 3 에서 differ 3 → "three_plus" (세 축 모두 불일치)."""
    # ei 는 open, sn/tf/jp 는 단일 글자
    fake = _fake({"ei": ["E", "I"], "sn": "S", "tf": "T", "jp": "P"},
                 reasons={"ei": "ambiguous"})
    # ENFJ: sn E? → S vs N differ, tf F vs T differ, jp J vs P differ
    out = compare_axes("ENFJ", fake)
    assert out["sure_count"] == 3
    assert out["differ_count"] == 3
    assert out["bucket"] == "three_plus"


def test_bucket_is_none_when_sure_count_zero():
    """4축 모두 두 글자 → sure_count 0, bucket None."""
    fake = _fake(
        {"ei": ["E", "I"], "sn": ["S", "N"], "tf": ["T", "F"], "jp": ["J", "P"]},
        reasons={"ei": "ambiguous", "sn": "ambiguous", "tf": "ambiguous", "jp": "weak"},
    )
    out = compare_axes("ENFJ", fake)
    assert out is not None
    assert out["sure_count"] == 0
    assert out["sure_match_count"] == 0
    assert out["differ_count"] == 0
    assert out["bucket"] is None
    assert out["open_axes"] == ["ei", "sn", "tf", "jp"]


def test_weak_jp_is_open_and_excluded():
    fake = _fake({"ei": "E", "sn": "N", "tf": "F", "jp": ["J", "P"]},
                 reasons={"jp": "weak"})
    out = compare_axes("ENFP", fake)
    jp = out["axes"][3]
    assert jp["two_letter"] is True
    assert jp["reason"] == "weak"
    assert jp["status"] == "open"
    assert out["open_axes"] == ["jp"]
    assert out["sure_count"] == 3
    assert out["bucket"] == "none"      # 나머지 3축 전부 match


# ============================================================
# 4) 삭제된 필드가 없음을 확인
# ============================================================
def test_removed_fields_absent():
    out = compare_axes("ENFJ", _fake_all_single())
    assert set(out) == RESULT_KEYS
    for removed in ("match_count", "weak_axes", "scored_count",
                    "match_count_scored", "bucket_scored"):
        assert removed not in out
    for axis in out["axes"]:
        assert set(axis) == {
            "axis", "user_letter", "saju_letters", "two_letter", "reason", "status",
        }


# ============================================================
# 5) 실제 axes4 × MBTI 16개 전수 (골든 7개)
# ============================================================
@pytest.mark.parametrize("date,time", GOLDEN_SLOTS)
def test_real_axes4_all_mbti_invariants(date, time):
    result = calculate_saju(birth_date=date, birth_time=time, **BASE)
    profile = build_semantic_profile(result)
    axes4_result = assess_axes4(result, profile)
    snapshot = copy.deepcopy(axes4_result)

    for mbti in ALL_MBTI:
        out = compare_axes(mbti, axes4_result)
        assert out is not None
        assert set(out) == RESULT_KEYS
        assert len(out["axes"]) == 4
        assert [a["axis"] for a in out["axes"]] == ["ei", "sn", "tf", "jp"]

        # 두 글자 축 수 = open 축 수, 단일 축 수 = sure_count
        two_letters = [a["axis"] for a in out["axes"] if a["two_letter"]]
        assert out["open_axes"] == two_letters
        assert out["sure_count"] == 4 - len(two_letters)
        assert out["sure_match_count"] + out["differ_count"] == out["sure_count"]

        # 두 글자 축은 항상 open
        for a in out["axes"]:
            if a["two_letter"]:
                assert a["status"] == "open"
            else:
                assert a["status"] in ("match", "differ")
                expected = "match" if a["user_letter"] in a["saju_letters"] else "differ"
                assert a["status"] == expected

        # bucket 규칙
        if out["sure_count"] == 0:
            assert out["bucket"] is None
        else:
            dc = out["differ_count"]
            expected_bucket = (
                "none" if dc == 0 else "one" if dc == 1 else "two" if dc == 2 else "three_plus"
            )
            assert out["bucket"] == expected_bucket

        # 결정론적
        assert compare_axes(mbti, axes4_result) == out

    # 입력 dict 불변
    assert axes4_result == snapshot


@pytest.mark.parametrize("date,time", GOLDEN_SLOTS)
def test_axes4_result_unchanged_by_mbti(date, time):
    result = calculate_saju(birth_date=date, birth_time=time, **BASE)
    profile = build_semantic_profile(result)
    axes4_result = assess_axes4(result, profile)
    before = copy.deepcopy(axes4_result)

    compare_axes("ENFJ", axes4_result)
    compare_axes("ISTP", axes4_result)
    assert axes4_result == before


def test_open_axes_consistency_on_real_data():
    """실제 데이터에서 open_axes 는 two_letter True 인 축과 정확히 일치."""
    for date, time in GOLDEN_SLOTS:
        result = calculate_saju(birth_date=date, birth_time=time, **BASE)
        profile = build_semantic_profile(result)
        axes4_result = assess_axes4(result, profile)
        expected_open = [
            axis for axis in ("ei", "sn", "tf", "jp")
            if axes4_result["axes"][axis]["two_letter"]
        ]
        out = compare_axes("ENFJ", axes4_result)
        assert out["open_axes"] == expected_open


