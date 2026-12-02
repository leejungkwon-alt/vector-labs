# tests/test_tengod_counts.py
"""십성 개수 집계 · 득령 판정 테스트 (4축 구현 1단계).

검증 원칙:
  - `count_ten_gods` 는 테스트 안에서 `ten_gods` 를 **직접 순회해 Counter 로 센 값**과
    비교한다(함수 내부 로직을 복사하지 않는다).
  - 득령은 support / oppose / None 세 경우를 실제 날짜로 고정한다.
"""

from collections import Counter

import pytest

from app.engine.calculator import calculate_saju
from app.engine.elements import BRANCH_HIDDEN_STEMS, TEN_GOD_CODES, get_ten_god
from app.engine.tengod_counts import (
    GROUP_NAMES,
    TEN_GOD_GROUPS,
    count_ten_gods,
    get_deukryeong,
)

BASE = dict(
    timezone_str="Asia/Seoul",
    longitude=126.9780,
    correction_mode="lmt",
    jasi_boundary=23,
    gender="M",
    target_year=2026,
)

# 문서 F의 골든 후보 7개
GOLDEN_SLOTS = [
    ("1974-02-24", "05:30:00"),
    ("1988-11-11", "04:00:00"),
    ("1990-03-15", "02:00:00"),
    ("1992-07-20", "00:30:00"),
    ("1985-05-05", "05:30:00"),
    ("1995-09-09", "03:30:00"),
    ("1980-01-01", "01:10:00"),
]


def _saju(birth_date, birth_time=None, mode="exact"):
    return calculate_saju(
        birth_date=birth_date,
        birth_time=birth_time,
        birth_time_mode=mode,
        **BASE,
    )


def _pillars(result):
    return {
        k: result[k]
        for k in ("year_pillar", "month_pillar", "day_pillar", "hour_pillar")
        if result.get(k)
    }


def _independent_counter(result):
    """ten_gods 를 직접 순회해 센다(함수 내부 로직 미사용)."""
    counter = Counter()
    for pillar_value in result["ten_gods"].values():
        if isinstance(pillar_value, dict):
            for code in pillar_value.values():
                if code and code != "ROLE_DAY_MASTER":
                    counter[code] += 1
    return counter


# ============================================================
# 1) 독립 검증 — ten_gods 직접 순회 + Counter
# ============================================================
@pytest.mark.parametrize("birth_date,birth_time", GOLDEN_SLOTS)
def test_counts_match_independent_counter(birth_date, birth_time):
    result = _saju(birth_date, birth_time)
    expected = _independent_counter(result)
    assert count_ten_gods(result)["counts"] == dict(expected)


@pytest.mark.parametrize("birth_date,birth_time", GOLDEN_SLOTS)
def test_counts_total_matches_letter_count(birth_date, birth_time):
    """시각이 있으면 일간을 뺀 7글자(년2·월2·일지1·시2)."""
    result = _saju(birth_date, birth_time)
    assert count_ten_gods(result)["total"] == 7


@pytest.mark.parametrize("birth_date,birth_time", GOLDEN_SLOTS)
def test_group_sums_match_detail_counts(birth_date, birth_time):
    result = _saju(birth_date, birth_time)
    actual = count_ten_gods(result)

    expected_groups = {name: 0 for name in GROUP_NAMES}
    for code, n in _independent_counter(result).items():
        expected_groups[TEN_GOD_GROUPS[code]] += n

    assert actual["groups"] == expected_groups
    assert sum(actual["groups"].values()) == actual["total"]


# ============================================================
# 2) 시각 미상 — 시주 기여 제외
# ============================================================
def test_time_unknown_excludes_hour_pillar():
    exact = _saju("1974-02-24", "05:30:00")
    day_only = _saju("1974-02-24", mode="day_only")

    assert day_only.get("hour_pillar") is None
    exact_counts = count_ten_gods(exact)
    day_counts = count_ten_gods(day_only)

    # 시각 있음: 7글자, 시각 미상: 년2 + 월2 + 일지1 = 5글자
    assert exact_counts["total"] == 7
    assert day_counts["total"] == 5

    # 시주(천간+지지) 기여만 빠져야 한다 → 독립 계산으로 확인
    expected = Counter()
    for pos, pillar_value in exact["ten_gods"].items():
        if pos == "hour_pillar" or not isinstance(pillar_value, dict):
            continue
        for code in pillar_value.values():
            if code and code != "ROLE_DAY_MASTER":
                expected[code] += 1
    assert day_counts["counts"] == dict(expected)


def test_noon_mode_also_has_hour_pillar():
    """noon(assumed)은 시주가 있으므로 7글자."""
    noon = _saju("1974-02-24", mode="noon")
    assert noon.get("hour_pillar") is not None
    assert count_ten_gods(noon)["total"] == 7


# ============================================================
# 3) 득령 — support / oppose / None
# ============================================================
def test_deukryeong_support_inseong():
    """1974-02-24: 월지 寅 정기 甲(木)이 일간 丙(火)을 生 → support/인성."""
    result = _saju("1974-02-24", "05:30:00")
    assert get_deukryeong(_pillars(result)) == {
        "relation_kind": "support",
        "role": "인성",
        "month_main_element": "木",
    }


def test_deukryeong_support_bigyeop():
    """1980-01-01: 월지 子 정기 癸(水) = 일간 癸(水) → support/비겁."""
    result = _saju("1980-01-01", "01:10:00")
    assert get_deukryeong(_pillars(result)) == {
        "relation_kind": "support",
        "role": "비겁",
        "month_main_element": "水",
    }


def test_deukryeong_oppose_siksang():
    """1988-11-11: 월지 亥 정기 壬(水)을 일간 庚(金)이 生 → oppose/식상.

    (이전 버전은 이 케이스를 '관성'으로 오분류했다 — 2026-12-02 정정)
    """
    result = _saju("1988-11-11", "04:00:00")
    assert get_deukryeong(_pillars(result)) == {
        "relation_kind": "oppose",
        "role": "식상",
        "month_main_element": "水",
    }


def test_deukryeong_oppose_gwansung():
    """1990-03-15: 월지 卯 정기 乙(木)이 일간 己(土)를 剋 → oppose/관성.

    (이전 버전은 이 케이스를 '기타'로 뭉갰다 — 2026-12-02 정정)
    """
    result = _saju("1990-03-15", "02:00:00")
    assert get_deukryeong(_pillars(result)) == {
        "relation_kind": "oppose",
        "role": "관성",
        "month_main_element": "木",
    }


def test_deukryeong_oppose_jaeseong():
    """재성(일간이 월지를 剋) 케이스 — 날짜로 직접 확인."""
    for date, time in GOLDEN_SLOTS:
        result = _saju(date, time)
        got = get_deukryeong(_pillars(result))
        if got["role"] == "재성":
            assert got["relation_kind"] == "oppose"
            return
    pytest.skip("골든 7개 중 재성 케이스 없음")


def test_deukryeong_none_when_pillars_incomplete():
    """월지/일간이 없거나 형식이 깨지면 None."""
    assert get_deukryeong({})["relation_kind"] is None
    assert get_deukryeong({"day_pillar": "丙申"})["relation_kind"] is None
    assert get_deukryeong({"month_pillar": "丙寅"})["relation_kind"] is None
    assert get_deukryeong({"month_pillar": "丙", "day_pillar": "丙申"})["relation_kind"] is None
    assert get_deukryeong({"month_pillar": "丙申", "day_pillar": "丙"})["relation_kind"] is None
    # 오행 표에 없는 글자(한글 지지 등) → None
    assert get_deukryeong({"month_pillar": "丙가", "day_pillar": "丙申"})["relation_kind"] is None


def test_deukryeong_ignores_hour_pillar():
    """시주가 있어도 없어도 결과 동일(월지 기반)."""
    exact = _saju("1974-02-24", "05:30:00")
    day_only = _saju("1974-02-24", mode="day_only")
    assert get_deukryeong(_pillars(exact)) == get_deukryeong(_pillars(day_only))


def test_deukryeong_is_pure():
    """같은 입력 → 같은 출력(전역 상태 없음)."""
    pillars = _pillars(_saju("1974-02-24", "05:30:00"))
    assert get_deukryeong(pillars) == get_deukryeong(dict(pillars))


# ============================================================
# 4) 독립 검증 — 엔진 십성(get_ten_god) → 계열 변환과 role 비교
# ============================================================
# 연도·월을 고르게 퍼뜨린 42개 날짜(6년 × 7개월)
SPREAD_DATES = []
for y in (1962, 1970, 1978, 1986, 1994, 2002):
    for m in (1, 3, 5, 7, 9, 11, 12):
        SPREAD_DATES.append((f"{y:04d}-{m:02d}-15", "09:15:00"))


def _engine_role(result):
    """engine 십성으로 월지 정기의 '진짜 계열'을 구한다(함수 내부 로직 미사용)."""
    day_stem = result["day_pillar"][0]
    month_branch = result["month_pillar"][1]
    hidden = BRANCH_HIDDEN_STEMS.get(month_branch, [])
    if not hidden:
        return None
    korean = get_ten_god(day_stem, hidden[0])
    code = TEN_GOD_CODES.get(korean, korean)
    return TEN_GOD_GROUPS.get(code)


@pytest.mark.parametrize("birth_date,birth_time", GOLDEN_SLOTS + SPREAD_DATES)
def test_role_matches_engine_ten_god_group(birth_date, birth_time):
    result = _saju(birth_date, birth_time)
    expected = _engine_role(result)
    got = get_deukryeong(_pillars(result))["role"]
    assert got == expected, f"{birth_date} {birth_time}: engine={expected} got={got}"


def test_all_five_roles_appear():
    """비겁/인성/식상/재성/관성 5가지 role 이 실제로 모두 나오는지."""
    seen = set()
    for date, time in GOLDEN_SLOTS + SPREAD_DATES:
        result = _saju(date, time)
        seen.add(get_deukryeong(_pillars(result))["role"])
    assert {"비겁", "인성", "식상", "재성", "관성"} <= seen, f"빠진 role: {seen}"
    assert "기타" not in seen

