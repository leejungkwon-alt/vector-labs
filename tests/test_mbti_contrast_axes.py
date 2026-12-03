# tests/test_mbti_contrast_axes.py
"""mbti_contrast 에 4축 비교(compare_axes)가 연결된 뒤의 계약 테스트."""

import copy
import json
import re

import pytest

from app.engine.calculator import calculate_saju
from app.semantic.axes4 import assess_axes4
from app.semantic.tagger import build_semantic_profile
from app.services.content.loader import load_pack
from app.services.content_writer import (
    _saju_result_for_temperament,
    write_mbti_contrast_section,
)
from app.services.entitlements import apply_entitlement_gate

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

ALL_MBTI = [e + s + t + j for e in "EI" for s in "SN" for t in "TF" for j in "JP"]
LANGS = ["ko", "en", "ja", "zh_cn", "es"]

NEW_FIELDS = (
    "compare_intro", "axes_compare", "compare_summary",
    "compare_open_note", "compare_count",
)


def _setup(date="1974-02-24", time="05:30:00"):
    result = calculate_saju(birth_date=date, birth_time=time, **BASE)
    profile = build_semantic_profile(result)
    axes4_result = assess_axes4(_saju_result_for_temperament(profile), profile)
    return result, profile, axes4_result


def _section(profile, axes4_result, mbti, lang="ko"):
    return write_mbti_contrast_section(profile, lang, mbti=mbti, axes4_result=axes4_result)


# ============================================================
# 1) 골든 7 × MBTI 16 — 새 필드 구조/규칙
# ============================================================
@pytest.mark.parametrize("date,time", GOLDEN_SLOTS)
def test_new_fields_structure_and_rules(date, time):
    _, profile, axes4_result = _setup(date, time)

    for mbti in ALL_MBTI:
        sec = _section(profile, axes4_result, mbti)
        assert sec is not None
        for field in NEW_FIELDS:
            assert field in sec, f"{mbti}: {field} 누락"

        ac = sec["axes_compare"]
        assert set(ac) == {
            "axes", "sure_count", "sure_match_count", "differ_count",
            "bucket", "open_axes",
        }
        assert len(ac["axes"]) == 4
        assert [a["axis"] for a in ac["axes"]] == ["ei", "sn", "tf", "jp"]
        for a in ac["axes"]:
            # saju_letters / reason / user_mbti 는 넣지 않는다
            assert set(a) == {"axis", "user_letter", "status", "two_letter"}
            assert a["status"] in ("match", "differ", "open")

        # sure_count == 4 - len(open_axes)
        assert ac["sure_count"] == 4 - len(ac["open_axes"])
        assert ac["sure_count"] == sum(1 for a in ac["axes"] if a["status"] != "open")

        # bucket 규칙
        dc = ac["differ_count"]
        if ac["sure_count"] == 0:
            assert ac["bucket"] is None
        else:
            expected = (
                "none" if dc == 0 else "one" if dc == 1 else "two" if dc == 2 else "three_plus"
            )
            assert ac["bucket"] == expected

        # label 이 axes4 ei 와 일치
        ei_letters = axes4_result["axes"]["ei"]["letters"]
        expected_label = "outward" if ei_letters == ["E"] else (
            "inward" if ei_letters == ["I"] else "balanced")
        assert sec["label"] == expected_label

        # link_key 매핑 일치
        ei_status = ac["axes"][0]["status"]
        assert sec["link_key"] == {
            "match": "match", "differ": "contrast", "open": "balanced",
        }[ei_status]


@pytest.mark.parametrize("date,time", GOLDEN_SLOTS)
def test_no_saju_four_letter_type_in_contrast(date, time):
    """mbti_contrast 결과에 사주 쪽 4글자 유형 문자열이 없어야 한다(입력 echo 제외)."""
    _, profile, axes4_result = _setup(date, time)
    for mbti in ALL_MBTI:
        sec = _section(profile, axes4_result, mbti)
        dumped = json.dumps(sec, ensure_ascii=False).replace(f'"{mbti}"', "")
        assert not re.search(r"\b[EI][NS][TF][JP]\b", dumped), f"{mbti}: 사주 4글자 유형 생성됨"


# ============================================================
# 2) 사용자 MBTI 를 바꿔도 temperament/axes4 불변
# ============================================================
def test_temperament_and_axes4_unaffected_by_mbti():
    _, profile, axes4_result = _setup()
    snapshot = copy.deepcopy(axes4_result)

    for mbti in ALL_MBTI:
        _section(profile, axes4_result, mbti)

    assert axes4_result == snapshot


def test_full_report_temperament_same_for_different_mbti():
    from app.services.content_writer import generate_full_report

    _, profile, _ = _setup()
    a = generate_full_report(profile, lang="ko", mbti=None)["sections"]["mbti_temperament"]
    b = generate_full_report(profile, lang="ko", mbti="INTP")["sections"]["mbti_temperament"]
    c = generate_full_report(profile, lang="ko", mbti="ENFJ")["sections"]["mbti_temperament"]
    assert a == b == c


# ============================================================
# 3) 정규화 / 폴백
# ============================================================
@pytest.mark.parametrize("raw", ["enfj", " enfj ", "EnFj"])
def test_mbti_is_normalized_for_compare(raw):
    """소문자·공백 입력은 strip().upper() 정규화되어 비교가 동작한다."""
    _, profile, axes4_result = _setup()
    sec = _section(profile, axes4_result, raw)

    reference = _section(profile, axes4_result, "ENFJ")
    assert sec["axes_compare"] == reference["axes_compare"]
    assert sec["compare_summary"] == reference["compare_summary"]
    assert sec["compare_count"] == reference["compare_count"]
    assert sec["label"] == reference["label"]
    assert sec["link_key"] == reference["link_key"]


def test_invalid_mbti_falls_back_to_legacy():
    """형식 오류 → compare_axes None → 기존 방식(신규 필드 없음)."""
    _, profile, axes4_result = _setup()
    for bad in ("XXXX", "INFPX", "1234"):
        sec = _section(profile, axes4_result, bad)
        assert sec is not None
        for field in NEW_FIELDS:
            assert field not in sec, f"{bad}: {field} 가 폴백에서 생성됨"
        assert sec["label"] in ("outward", "inward", "balanced")
        assert sec["link_key"] in ("match", "contrast", "balanced")


def test_axes4_result_none_falls_back():
    """axes4_result 미전달 → 폴백(신규 필드 없음)."""
    _, profile, _ = _setup()
    sec = write_mbti_contrast_section(profile, "ko", mbti="ENFJ", axes4_result=None)
    assert sec is not None
    for field in NEW_FIELDS:
        assert field not in sec


def test_fallback_label_uses_assess_contrast():
    """폴백일 때 label 은 옛 assess_contrast 결과를 따른다."""
    from app.semantic.contrast import assess_contrast

    _, profile, _ = _setup()
    sec = write_mbti_contrast_section(profile, "ko", mbti="ENFJ", axes4_result=None)
    assert sec["label"] == assess_contrast(profile)["label"]
    expected_key = {
        ("outward", "E"): "match", ("outward", "I"): "contrast",
        ("inward", "E"): "contrast", ("inward", "I"): "match",
    }.get((sec["label"], "E"), "balanced")
    assert sec["link_key"] == expected_key


def test_mbti_none_returns_none():
    _, profile, axes4_result = _setup()
    assert write_mbti_contrast_section(profile, "ko", mbti=None,
                                       axes4_result=axes4_result) is None
    assert write_mbti_contrast_section(profile, "ko", mbti="",
                                       axes4_result=axes4_result) is None


# ============================================================
# 4) 무료 게이팅 — 새 필드 4개 유지, detail_slots 잠금
# ============================================================
def test_free_tier_keeps_new_fields_locks_detail_slots():
    _, profile, axes4_result = _setup()
    sec = _section(profile, axes4_result, "ENFJ")
    assert "detail_slots" in sec

    report = {"meta": {}, "sections": {"mbti_contrast": copy.deepcopy(sec)}}
    gated = apply_entitlement_gate(report, "free")
    out = gated["sections"]["mbti_contrast"]

    for field in NEW_FIELDS:
        assert field in out, f"무료에서 {field} 누락"
        assert out[field] == sec[field]
    assert "detail_slots" not in out
    assert "detail_slots" in out["locked_fields"]


def test_paid_tier_keeps_everything():
    _, profile, axes4_result = _setup()
    sec = _section(profile, axes4_result, "ENFJ")
    report = {"meta": {}, "sections": {"mbti_contrast": copy.deepcopy(sec)}}
    gated = apply_entitlement_gate(report, "premium")
    assert gated["sections"]["mbti_contrast"] == sec


# ============================================================
# 5) 팩 키 (5개 언어)
# ============================================================
@pytest.mark.parametrize("lang", LANGS)
def test_compare_pack_keys_exist(lang):
    pack = load_pack(lang, "mbti_contrast")
    summary = pack.get("COMPARE_SUMMARY") or {}
    assert set(summary) == {"none", "one", "two", "three_plus"}
    for bucket, text in summary.items():
        assert isinstance(text, str) and text.strip(), f"{lang}: {bucket}"
    assert "{axes}" in (pack.get("COMPARE_OPEN_NOTE") or "")
    count_tpl = pack.get("COMPARE_COUNT") or ""
    assert "{sure}" in count_tpl and "{match}" in count_tpl


@pytest.mark.parametrize("lang", LANGS)
def test_compare_axis_names_exist(lang):
    """COMPARE_AXIS_NAMES 4개 키가 5개 언어 팩 모두에 있고 값이 비어 있지 않다."""
    names = (load_pack(lang, "mbti_contrast").get("COMPARE_AXIS_NAMES") or {})
    assert set(names) == {"ei", "sn", "tf", "jp"}, f"{lang}: {sorted(names)}"
    for axis, text in names.items():
        assert isinstance(text, str) and text.strip(), f"{lang}: {axis}"



@pytest.mark.parametrize("lang", LANGS)
def test_compare_fields_render_in_all_langs(lang):
    _, profile, axes4_result = _setup()
    sec = _section(profile, axes4_result, "ENFJ", lang=lang)
    assert sec["compare_summary"]
    assert sec["compare_count"]
    if sec["axes_compare"]["open_axes"]:
        assert sec["compare_open_note"]
    else:
        assert sec["compare_open_note"] == ""


def test_open_note_uses_compare_axis_names():
    """open 축 문구는 mbti_contrast 팩의 COMPARE_AXIS_NAMES 를 쓴다(temperament 팩 의존 없음)."""
    _, profile, axes4_result = _setup()
    sec = _section(profile, axes4_result, "ENFJ", lang="ko")
    open_axes = sec["axes_compare"]["open_axes"]
    if not open_axes:
        pytest.skip("이 골든은 open 축이 없음")

    names = load_pack("ko", "mbti_contrast")["COMPARE_AXIS_NAMES"]
    expected_names = ", ".join(names[a] for a in open_axes)
    assert expected_names in sec["compare_open_note"]


@pytest.mark.parametrize("lang", LANGS)
def test_open_note_has_no_axis_title_or_hangul_josa(lang):
    """open 문구에 temperament 축 제목("보는 방식" 등)이나 "은(는)" 이 없어야 한다."""
    _, profile, axes4_result = _setup()
    sec = _section(profile, axes4_result, "ENFJ", lang=lang)
    note = sec["compare_open_note"]

    assert "은(는)" not in note
    assert "(는)" not in note

    temper_titles = list((load_pack(lang, "mbti_temperament").get("AXIS_TITLES") or {}).values())
    for title in temper_titles:
        assert title not in note, f"{lang}: temperament 제목 '{title}' 이 문구에 섞임"

    if sec["axes_compare"]["open_axes"]:
        own_names = load_pack(lang, "mbti_contrast")["COMPARE_AXIS_NAMES"]
        for axis in sec["axes_compare"]["open_axes"]:
            assert own_names[axis] in note, f"{lang}: {axis} 이름 누락"



def test_bucket_none_yields_empty_summary():
    """bucket None(sure_count 0) 이면 compare_summary 는 빈 문자열."""
    from app.semantic.axes_compare import compare_axes

    fake_axes4 = {
        "axes": {
            "ei": {"letters": ["E", "I"], "two_letter": True, "reason": "ambiguous"},
            "sn": {"letters": ["S", "N"], "two_letter": True, "reason": "ambiguous"},
            "tf": {"letters": ["T", "F"], "two_letter": True, "reason": "ambiguous"},
            "jp": {"letters": ["J", "P"], "two_letter": True, "reason": "weak"},
        },
        "display": "ENFJ|ISFP",
        "hour_signals_excluded": False,
    }
    assert compare_axes("ENFJ", fake_axes4)["bucket"] is None

    _, profile, _ = _setup()
    sec = write_mbti_contrast_section(profile, "ko", mbti="ENFJ", axes4_result=fake_axes4)
    assert sec["axes_compare"]["bucket"] is None
    assert sec["compare_summary"] == ""
    # sure_count == 0 이면 compare_count 도 빈 문자열 (수정 전: "확실하게 본 0개 축 중 0개가 같아요.")
    assert sec["compare_count"] == ""
    assert sec["label"] == "balanced"
    assert sec["link_key"] == "balanced"


# ============================================================
# 6) bucket 4종이 실제 데이터에서 생성되는지 전수 확인
# ============================================================
def test_all_four_buckets_occur_in_golden_data():
    """골든 7 × MBTI 16 에서 bucket 4종(none/one/two/three_plus)이 모두 생성된다."""
    seen = {}
    for date, time in GOLDEN_SLOTS:
        _, profile, axes4_result = _setup(date, time)
        for mbti in ALL_MBTI:
            sec = _section(profile, axes4_result, mbti)
            bucket = sec["axes_compare"]["bucket"]
            if bucket is not None and bucket not in seen:
                seen[bucket] = (date, time, mbti)

    assert set(seen) == {"none", "one", "two", "three_plus"}, f"누락 bucket: {sorted(seen)}"
    # bucket=two 실례가 최소 1건 존재
    assert "two" in seen


# ============================================================
# 7) compare_intro — 비교 성공 시 존재, 폴백 시 없음
# ============================================================
@pytest.mark.parametrize("date,time", GOLDEN_SLOTS)
def test_compare_intro_present_when_compare_succeeds(date, time):
    _, profile, axes4_result = _setup(date, time)
    for mbti in ALL_MBTI:
        sec = _section(profile, axes4_result, mbti)
        assert "compare_intro" in sec, f"{mbti}: compare_intro 누락"
        assert isinstance(sec["compare_intro"], str)
        assert sec["compare_intro"].strip(), f"{mbti}: compare_intro 비어 있음"
        # 팩 문구와 동일
        assert sec["compare_intro"] == load_pack("ko", "mbti_contrast")["COMPARE_INTRO"]


@pytest.mark.parametrize("lang", LANGS)
def test_compare_intro_present_in_all_langs(lang):
    _, profile, axes4_result = _setup()
    sec = _section(profile, axes4_result, "ENFJ", lang=lang)
    assert sec["compare_intro"]
    assert sec["compare_intro"] == load_pack(lang, "mbti_contrast")["COMPARE_INTRO"]


def test_compare_intro_absent_in_fallback():
    """폴백(axes4_result=None / 형식 오류 mbti)에는 compare_intro 가 없다."""
    _, profile, axes4_result = _setup()

    sec_none = write_mbti_contrast_section(profile, "ko", mbti="ENFJ", axes4_result=None)
    assert "compare_intro" not in sec_none

    for bad in ("XXXX", "INFPX", "1234"):
        sec_bad = _section(profile, axes4_result, bad)
        assert "compare_intro" not in sec_bad, f"{bad}: 폴백인데 compare_intro 존재"


@pytest.mark.parametrize("lang", LANGS)
def test_compare_intro_key_in_all_packs(lang):
    """COMPARE_INTRO 키가 5개 언어 팩 모두에 있고 비어 있지 않다."""
    value = load_pack(lang, "mbti_contrast").get("COMPARE_INTRO")
    assert isinstance(value, str) and value.strip(), f"{lang}: COMPARE_INTRO 누락/빈 값"


# ============================================================
# 8) 금지 표현 검사 (ko/en)
# ============================================================
def _compare_strings(pack):
    """COMPARE_* + LINK headline 3개를 모아 (키, 문구)로 돌려준다."""
    out = []
    out.append(("COMPARE_INTRO", pack.get("COMPARE_INTRO", "")))
    for bucket, text in (pack.get("COMPARE_SUMMARY") or {}).items():
        out.append((f"COMPARE_SUMMARY.{bucket}", text))
    out.append(("COMPARE_OPEN_NOTE", pack.get("COMPARE_OPEN_NOTE", "")))
    out.append(("COMPARE_COUNT", pack.get("COMPARE_COUNT", "")))
    out.append(("COMPARE_COUNT_NONE", pack.get("COMPARE_COUNT_NONE", "")))
    for key, entry in (pack.get("LINK") or {}).items():
        out.append((f"LINK.{key}.headline", (entry or {}).get("headline", "")))
    return out


@pytest.mark.parametrize("lang", ["ko", "en"])
def test_compare_wording_has_no_forbidden_phrases(lang):
    pack = load_pack(lang, "mbti_contrast")
    entries = _compare_strings(pack)

    # 공통 금지어 (AI 상담 류)
    common_banned = ["AI", "인공지능", "상담", "chatbot", "counseling"]
    if lang == "ko":
        banned = common_banned + ["사주가 맞", "MBTI가 틀"]
    else:
        banned = common_banned + [
            "you are definitely",
            "your MBTI is wrong",
            "your saju is right",
        ]

    hits = []
    for name, text in entries:
        for term in banned:
            if term in text:
                hits.append((name, term, text[:40]))
    assert not hits, f"{lang} 금지 표현: {hits}"

    # "진짜 나/진짜 너" 는 **단정형(긍정)** 만 금지한다.
    # 부정문("어느 쪽이 진짜라는 뜻은 아니고", "does not mean one side is the real you")은
    # 오히려 단정을 피하는 허용 문구이므로 통과시킨다.
    if lang == "ko":
        assertive_real_self = ["진짜 나는", "진짜 나야", "이게 진짜 나"]
        for name, text in entries:
            for term in assertive_real_self:
                assert term not in text, f"ko 단정 '진짜 나' 발견: {name} / {term}"
    else:
        for name, text in entries:
            assert "you are the real you" not in text
            assert "is your true self" not in text



def test_ko_allow_mismatch_phrase():
    """'틀린 건 아니에요' 허용 문구가 실제로 존재(금지와 혼동 방지)."""
    intro = load_pack("ko", "mbti_contrast")["COMPARE_INTRO"]
    assert "틀린 건 아니에요" in intro
    # 금지어("MBTI가 틀")는 없어야 한다
    assert "MBTI가 틀" not in intro


def test_link_headlines_reflect_energy_direction_wording():
    """LINK headline 3개가 '에너지 방향' 관점 문구로 교체되었는지."""
    ko = load_pack("ko", "mbti_contrast")["LINK"]
    assert ko["match"]["headline"] == "에너지 방향은 타고난 대로예요"
    assert ko["contrast"]["headline"] == "에너지 방향은 살면서 달라졌을 수 있어요"
    assert ko["balanced"]["headline"] == "에너지 방향은 한쪽으로 정하기 어려워요"

    en = load_pack("en", "mbti_contrast")["LINK"]
    assert en["match"]["headline"] == "Your energy direction follows your inborn temperament"
    assert en["contrast"]["headline"] == "Your energy direction may have shifted as you grew"
    assert en["balanced"]["headline"] == "Your energy direction is hard to pin to one side"


# ============================================================
# 9) compare_count — 일치 0개일 때 전용 문구(COMPARE_COUNT_NONE)
# ============================================================
def _fake_axes4_all_single(ei="E", sn="N", tf="F", jp="J"):
    """4축 모두 단일 글자(확정)인 fake axes4 결과.

    `compare_axes` 가 요구하는 최소 구조:
      {"axes": {axis: {"letters": [str], "two_letter": False, "reason": "confirmed"}}}
    """
    return {
        "axes": {
            "ei": {"letters": [ei], "two_letter": False, "reason": "confirmed"},
            "sn": {"letters": [sn], "two_letter": False, "reason": "confirmed"},
            "tf": {"letters": [tf], "two_letter": False, "reason": "confirmed"},
            "jp": {"letters": [jp], "two_letter": False, "reason": "confirmed"},
        },
        "display": f"{ei}{sn}{tf}{jp}",
        "hour_signals_excluded": False,
    }


# 사주 4축 = ESTJ, 사용자 MBTI = INFP → 4축 모두 반대(sure_match_count == 0)
NO_MATCH_AXES4 = _fake_axes4_all_single("E", "S", "T", "J")
NO_MATCH_MBTI = "INFP"


@pytest.mark.parametrize("lang", LANGS)
def test_compare_count_when_no_axis_matches(lang):
    """일치 축이 하나도 없으면 compare_count 가 COMPARE_COUNT_NONE 문구를 쓴다."""
    from app.semantic.axes_compare import compare_axes

    cmp_result = compare_axes(NO_MATCH_MBTI, NO_MATCH_AXES4)
    assert cmp_result["sure_match_count"] == 0
    assert cmp_result["sure_count"] > 0

    _, profile, _ = _setup()
    sec = write_mbti_contrast_section(
        profile, lang, mbti=NO_MATCH_MBTI, axes4_result=NO_MATCH_AXES4
    )
    assert sec["axes_compare"]["sure_match_count"] == 0
    assert sec["axes_compare"]["sure_count"] > 0

    text = sec["compare_count"]
    assert text, f"{lang}: compare_count 가 비어 있음"
    assert "{" not in text, f"{lang}: 자리표시자 미치환: {text}"
    if lang == "ko":
        assert "없어요" in text, f"ko: 전용 문구가 아님: {text}"
        assert "0개" not in text, f"ko: '0개' 표현이 남음: {text}"


def test_compare_count_keeps_normal_text_when_some_match():
    """일치 축이 1개 이상이면 기존 COMPARE_COUNT 문구를 그대로 쓴다."""
    # 사주 4축 = ESTJ, 사용자 MBTI = ESFJ → ei/sn/jp 일치, tf 반대
    axes4_result = _fake_axes4_all_single("E", "S", "T", "J")
    _, profile, _ = _setup()
    sec = write_mbti_contrast_section(
        profile, "ko", mbti="ESFJ", axes4_result=axes4_result
    )
    assert sec["axes_compare"]["sure_match_count"] >= 1
    assert "개는 지금의 나와 같은 쪽이에요" in sec["compare_count"]
    assert "없어요" not in sec["compare_count"]


@pytest.mark.parametrize("lang", LANGS)
def test_compare_count_none_pack_keys_exist(lang):
    """COMPARE_COUNT_NONE 은 {sure} 자리표시자만 쓰고 {match} 는 쓰지 않는다."""
    pack = load_pack(lang, "mbti_contrast")
    tpl = pack.get("COMPARE_COUNT_NONE") or ""
    assert tpl.strip(), f"{lang}: COMPARE_COUNT_NONE 없음/빈 값"
    assert "{sure}" in tpl, f"{lang}: {sure} 자리표시자 없음"
    assert "{match}" not in tpl, f"{lang}: {match} 자리표시자가 남음"
    # 기존 COMPARE_COUNT 는 그대로 유지(문구 변경 금지)
    assert "{sure}" in (pack.get("COMPARE_COUNT") or "")
    assert "{match}" in (pack.get("COMPARE_COUNT") or "")


def test_compare_count_falls_back_without_none_key(monkeypatch):
    """COMPARE_COUNT_NONE 이 없으면 예외 없이 기존 COMPARE_COUNT 문장으로 폴백한다."""
    import app.services.content_writer as cw

    real_load_pack = cw.load_pack

    def fake_load_pack(lang, section):
        pack = real_load_pack(lang, section)
        if section == "mbti_contrast":
            pack = dict(pack)
            pack.pop("COMPARE_COUNT_NONE", None)
        return pack

    monkeypatch.setattr(cw, "load_pack", fake_load_pack)

    _, profile, _ = _setup()
    sec = write_mbti_contrast_section(
        profile, "ko", mbti=NO_MATCH_MBTI, axes4_result=NO_MATCH_AXES4
    )
    assert sec["axes_compare"]["sure_match_count"] == 0
    text = sec["compare_count"]
    assert text, "폴백인데 compare_count 가 비어 있음"
    assert "{" not in text
    # 기존 COMPARE_COUNT 문구 형태(match 자리 포함)로 폴백
    assert "0개는 지금의 나와 같은 쪽이에요" in text
    # 전용 문구는 쓰이지 않음
    assert "같은 쪽은 없어요" not in text






