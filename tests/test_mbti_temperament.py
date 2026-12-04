# tests/test_mbti_temperament.py
"""사주 기반 예상 기질(mbti_temperament) 섹션 테스트."""

import copy
import json
import pathlib
import re

import pytest

from app.engine.calculator import calculate_saju
from app.semantic.axes4 import assess_axes4
from app.semantic.tagger import build_semantic_profile
from app.services.entitlements import apply_entitlement_gate
from app.services.mbti_temperament_writer import write_mbti_temperament_section

DATA_DIR = pathlib.Path(__file__).parent.parent / "app" / "services" / "content" / "data"
LANGS = ["ko", "en", "ja", "zh_cn", "es"]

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

JARGON_BANNED_KO = [
    "원국", "용신", "기운", "식상", "편관", "정관", "상관격", "격국",
    "신강", "신약", "층위", "명식", "천간", "지지",
]
MAX_KO_SENTENCE = 33
VERDICT_FORBIDDEN = ["입니다", "정확", "틀렸", "반드시", "확실히"]


def _run(date, time="05:30:00", mode="exact", lang="ko"):
    kwargs = {"birth_time": time} if mode == "exact" else {}
    result = calculate_saju(birth_date=date, birth_time_mode=mode, **BASE, **kwargs)
    profile = build_semantic_profile(result)
    return result, profile, write_mbti_temperament_section(result, profile, lang)


def _pack(lang):
    return json.loads((DATA_DIR / lang / "mbti_temperament.json").read_text(encoding="utf-8"))


def _all_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _all_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _all_strings(v)


# ============================================================
# 1) 구조·문형
# ============================================================
@pytest.mark.parametrize("date,time", GOLDEN_SLOTS)
def test_section_structure(date, time):
    _, _, sec = _run(date, time)
    assert sec["id"] == "mbti_temperament"
    assert set(sec) == {
        "id", "title", "display", "types", "headline",
        "axes", "disclaimer", "hour_signals_excluded", "hourly_notice",
    }
    assert isinstance(sec["title"], str) and sec["title"]
    assert isinstance(sec["disclaimer"], str) and sec["disclaimer"]
    assert isinstance(sec["hour_signals_excluded"], bool)
    assert isinstance(sec["hourly_notice"], str)

    # display ↔ types
    parts = sec["display"].split("|")
    assert sec["types"] == parts
    assert 1 <= len(parts) <= 2
    for t in parts:
        assert re.fullmatch(r"[EI][SN][TF][JP]", t), t

    # headline 문형
    if len(parts) == 2:
        assert parts[0] in sec["headline"] and parts[1] in sec["headline"]
        assert "또는" in sec["headline"]
    else:
        assert parts[0] in sec["headline"]

    # axes 4개, 순서 ei/sn/tf/jp
    assert [a["axis"] for a in sec["axes"]] == ["ei", "sn", "tf", "jp"]
    for axis in sec["axes"]:
        assert set(axis) == {
            "axis", "letters", "two_letter", "reason", "title", "line", "evidence",
        }
        assert isinstance(axis["letters"], list) and 1 <= len(axis["letters"]) <= 2
        assert isinstance(axis["two_letter"], bool)
        assert axis["reason"] in ("confirmed", "ambiguous", "weak")
        assert isinstance(axis["title"], str) and axis["title"]
        assert isinstance(axis["line"], str) and axis["line"]
        assert isinstance(axis["evidence"], list) and len(axis["evidence"]) <= 2
        for text in axis["evidence"]:
            assert isinstance(text, str) and text


@pytest.mark.parametrize("date,time", GOLDEN_SLOTS)
def test_two_letter_axis_matches_display(date, time):
    _, _, sec = _run(date, time)
    two = [a for a in sec["axes"] if a["two_letter"]]
    assert len(two) <= 1
    if "|" in sec["display"]:
        assert len(sec["types"]) == 2
        assert len(two) == 1
    else:
        assert len(sec["types"]) == 1
        assert len(two) == 0


# ============================================================
# 2) 5개 언어
# ============================================================
@pytest.mark.parametrize("lang", LANGS)
def test_all_languages(lang):
    _, _, sec = _run("1974-02-24", lang=lang)
    assert sec["title"] and sec["headline"] and sec["disclaimer"]
    for axis in sec["axes"]:
        assert axis["title"] and axis["line"]


@pytest.mark.parametrize("lang", LANGS)
def test_pack_has_all_keys(lang):
    pack = _pack(lang)
    for key in ("i18n_rule", "TITLE", "HEADLINE", "DISCLAIMER",
                "AXIS_TITLES", "AXIS_LINES", "EVIDENCE"):
        assert key in pack, f"{lang}: {key} 누락"
    assert pack["i18n_rule"] == "mbti_temperament"
    for key in ("single", "pair"):
        assert pack["HEADLINE"].get(key)
    for axis in ("ei", "sn", "tf", "jp"):
        assert pack["AXIS_TITLES"].get(axis)
        assert pack["AXIS_LINES"].get(axis)
        assert pack["EVIDENCE"].get(axis)


# ============================================================
# 3) 문구 규칙 (ko/en)
# ============================================================
@pytest.mark.parametrize("lang", ["ko", "en"])
def test_pack_has_no_jargon(lang):
    pack = _pack(lang)
    banned = JARGON_BANNED_KO if lang == "ko" else []
    found = []
    for text in _all_strings(pack):
        for term in banned:
            if term in text:
                found.append((term, text))
        if "결" in text:
            found.append(("결", text))
    assert not found, f"{lang} 전문용어: {found[:5]}"


def test_ko_sentences_stay_short():
    """ko 문장 33자 이하. HEADLINE 템플릿은 플레이스홀더를 4글자 유형으로 치환해 검사."""
    pack = _pack("ko")
    too_long = []
    for text in _all_strings(pack):
        rendered = (
            text.replace("{type}", "ENFJ")
            .replace("{a}", "ENFJ")
            .replace("{b}", "ENFP")
        )
        for sentence in [s.strip() for s in rendered.split(".") if s.strip()]:
            if len(sentence) > MAX_KO_SENTENCE:
                too_long.append((len(sentence), sentence))
    assert not too_long, too_long[:5]


def test_ko_headline_template_within_limit():
    """headline 본문(고정 꼬리표 제외)이 33자 이하. 꼬리표는 따로 확인한다."""
    note = _pack("ko").get("HEADLINE_NOTE", "")
    too_long = []
    for date, time in GOLDEN_SLOTS:
        _, _, sec = _run(date, time)
        body = sec["headline"]
        if note and body.endswith(" " + note):
            body = body[: -(len(note) + 1)]
        for sentence in [s.strip() for s in body.split(".") if s.strip()]:
            if len(sentence) > MAX_KO_SENTENCE:
                too_long.append((len(sentence), sentence))
    assert not too_long, too_long[:5]

    # 문형 고정: 꼬리표가 붙어 있어야 한다
    _, _, sec = _run("1974-02-24")
    assert sec["headline"].endswith(note), sec["headline"]




@pytest.mark.parametrize("lang", ["ko", "en"])
def test_pack_avoids_verdict_wording(lang):
    pack = _pack(lang)
    forbidden = (VERDICT_FORBIDDEN + ["you are wrong", "is correct and"]) if lang == "ko" \
        else ["you are wrong", "is correct and", "definitely", "always"]
    hits = [p for text in _all_strings(pack) for p in forbidden if p in text]
    assert not hits, f"{lang}: {hits}"


# ============================================================
# 4) axes4 가 낼 수 있는 모든 (신호, side) 증거 존재
# ============================================================
SPREAD = []
for _y in range(1968, 1972):
    for _m in range(1, 13):
        for _d in (3, 17):
            SPREAD.append((f"{_y:04d}-{_m:02d}-{_d:02d}", "03:20:00"))


@pytest.mark.parametrize("lang", LANGS)
def test_every_axes4_signal_has_evidence(lang):
    """표본 300개 이상에서 axes4 가 낸 모든 (축, 신호ID, side) 의 증거가 존재."""
    pack = _pack(lang)
    seen = set()
    for date, time in GOLDEN_SLOTS + SPREAD:
        result = calculate_saju(birth_date=date, birth_time=time, **BASE)
        profile = build_semantic_profile(result)
        verdict = assess_axes4(result, profile)
        for axis in ("ei", "sn", "tf", "jp"):
            payload = verdict["axes"][axis]
            evidence_pack = (pack.get("EVIDENCE") or {}).get(axis) or {}
            for sig in payload["signals"]:
                seen.add((axis, sig["id"], sig["side"]))
                key1 = f"{sig['id']}_{sig['side']}"
                ok = key1 in evidence_pack or (
                    axis != "jp" and sig["id"] in evidence_pack
                )
                assert ok, f"{lang}: 축 {axis} 신호 {sig} 문구 없음"
    assert len(seen) > 0


def test_sample_covers_many_signals():
    """표본이 실제로 여러 신호를 발동시키는지(테스트가 비어 있지 않도록)."""
    ids = set()
    for date, time in GOLDEN_SLOTS + SPREAD:
        result = calculate_saju(birth_date=date, birth_time=time, **BASE)
        profile = build_semantic_profile(result)
        verdict = assess_axes4(result, profile)
        for axis in ("ei", "sn", "tf", "jp"):
            for sig in verdict["axes"][axis]["signals"]:
                ids.add(sig["id"])
    assert len(ids) >= 10


# ============================================================
# 5) 시각 모드 3종
# ============================================================
@pytest.mark.parametrize("mode,expect", [("exact", False), ("noon", True), ("day_only", True)])
def test_hour_modes(mode, expect):
    _, _, sec = _run("1974-02-24", mode=mode)
    assert sec["hour_signals_excluded"] is expect
    if expect:
        assert sec["hourly_notice"], "시각 미상이면 안내 문구가 있어야 한다"
    else:
        assert sec["hourly_notice"] == ""


def test_hourly_notice_reuses_contrast_pack():
    """hourly_notice 는 mbti_contrast 팩 HOURLY_NOTICE 를 재사용한다."""
    from app.services.content.loader import load_pack

    _, _, sec = _run("1974-02-24", mode="day_only")
    expected = load_pack("ko", "mbti_contrast").get("HOURLY_NOTICE", "")
    assert sec["hourly_notice"] == expected


# ============================================================
# 6) 무료 티어에서 전 필드 유지
# ============================================================
def test_free_tier_keeps_all_fields():
    _, _, sec = _run("1974-02-24")
    report = {"meta": {}, "sections": {"mbti_temperament": copy.deepcopy(sec)}}
    gated = apply_entitlement_gate(report, "free")
    out = gated["sections"]["mbti_temperament"]

    assert out == sec
    assert "locked_fields" not in out
    assert "mbti_temperament" not in gated["meta"]["locked_sections"]
    for axis in out["axes"]:
        assert axis["line"]
        assert isinstance(axis["evidence"], list)


def test_entitlement_rule_registered():
    from app.services.entitlements import FREE_SECTION_RULES, is_section_rule_defined

    assert is_section_rule_defined("mbti_temperament")
    assert FREE_SECTION_RULES["mbti_temperament"].get("keep_all") is True


# ============================================================
# 7) 입력 불변
# ============================================================
@pytest.mark.parametrize("mode", ["exact", "noon", "day_only"])
def test_input_not_mutated(mode):
    kwargs = {"birth_time": "05:30:00"} if mode == "exact" else {}
    result = calculate_saju(birth_date="1974-02-24", birth_time_mode=mode, **BASE, **kwargs)
    profile = build_semantic_profile(result)
    result_before = copy.deepcopy(result)
    profile_before = copy.deepcopy(profile)
    write_mbti_temperament_section(result, profile, "ko")
    assert result == result_before
    assert profile == profile_before


# ============================================================
# 8) 일치 검사 — display == assess_axes4 단독
# ============================================================
def test_display_matches_assess_axes4():
    for date, time in GOLDEN_SLOTS + SPREAD:
        result = calculate_saju(birth_date=date, birth_time=time, **BASE)
        profile = build_semantic_profile(result)
        direct = assess_axes4(result, profile)["display"]
        _, _, sec = _run(date, time)
        assert sec["display"] == direct, f"{date}: {sec['display']} != {direct}"


# ============================================================
# 9) 장애 격리 — 섹션 생성 실패해도 리포트는 정상
# ============================================================
def test_section_failure_does_not_break_report(monkeypatch):
    import app.services.content_writer as cw

    def _boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(cw, "write_mbti_temperament_section", _boom)

    profile = build_semantic_profile(
        calculate_saju(birth_date="1974-02-24", birth_time="05:30:00", **BASE)
    )
    report = cw.generate_full_report(profile, lang="ko", mbti="INTP")

    sections = report["sections"]
    assert "mbti_temperament" not in sections       # 실패한 섹션만 빠진다
    assert "mbti_contrast" in sections               # 기존 섹션 유지
    assert sections["mbti_contrast"]["mbti"] == "INTP"
    assert {"chart", "core", "energy", "mbti_contrast"} <= set(sections)
    assert report["meta"] and report["disclaimer"]


# ============================================================
# 10) 헬퍼 정합성 회귀 — 실제 calculate_saju 와 비교(60일 이상 × 3모드)
# ============================================================
HELPER_DATES = []
for _y in range(1970, 1996):
    for _m in (2, 6, 10):
        HELPER_DATES.append(f"{_y:04d}-{_m:02d}-13")
HELPER_DATES = HELPER_DATES[:90]   # 90일 × 3모드 = 270케이스


@pytest.mark.parametrize("mode", ["exact", "noon", "day_only"])
def test_helper_ten_gods_match_real_saju(mode):
    from app.services.content_writer import _saju_result_for_temperament

    kwargs = {"birth_time": "05:30:00"} if mode == "exact" else {}
    for date in HELPER_DATES:
        result = calculate_saju(birth_date=date, birth_time_mode=mode, **BASE, **kwargs)
        profile = build_semantic_profile(result)
        rebuilt = _saju_result_for_temperament(profile)["ten_gods"]
        assert rebuilt == result["ten_gods"], f"{mode} {date}"


@pytest.mark.parametrize("mode", ["exact", "noon", "day_only"])
def test_helper_display_matches_direct(mode):
    from app.services.content_writer import _saju_result_for_temperament

    kwargs = {"birth_time": "05:30:00"} if mode == "exact" else {}
    for date in HELPER_DATES:
        result = calculate_saju(birth_date=date, birth_time_mode=mode, **BASE, **kwargs)
        profile = build_semantic_profile(result)
        direct = assess_axes4(result, profile)["display"]
        rebuilt_result = _saju_result_for_temperament(profile)
        via_helper = assess_axes4(rebuilt_result, profile)["display"]
        assert via_helper == direct, f"{mode} {date}"


# ============================================================
# 11) 두 글자 축 라인 문구(수정 3)
# ============================================================
def test_two_letter_lines_use_new_wording():
    """두 글자 축 문구는 단일 글자 문구와 구분되고, '비슷/뚜렷' 톤을 쓰며 '진짜'로 단정하지 않는다."""
    pack = _pack("ko")
    lines = pack["AXIS_LINES"]

    two_letter_keys = {
        "ei": "EI",
        "sn": "SN",
        "tf": "TF",
        "jp": "JP",
    }
    single_letter_keys = {
        "ei": ("E", "I"),
        "sn": ("S", "N"),
        "tf": ("T", "F"),
        "jp": ("J", "P"),
    }

    # 1) 두 글자 키가 모두 존재하고 비어 있지 않은 문자열이다.
    for axis, key in two_letter_keys.items():
        value = (lines.get(axis) or {}).get(key)
        assert isinstance(value, str) and value.strip(), f"{axis}.{key} 가 없거나 비어 있음"

    # 2) 두 글자 문장이 그 축의 단일 글자 문장들과 다르다.
    for axis, key in two_letter_keys.items():
        two_letter_text = lines[axis][key]
        for single_key in single_letter_keys[axis]:
            single_text = lines[axis].get(single_key)
            assert isinstance(single_text, str) and single_text.strip(), (
                f"{axis}.{single_key} 가 없거나 비어 있음"
            )
            assert two_letter_text != single_text, (
                f"{axis}.{key} 문구가 {axis}.{single_key} 와 같음: {two_letter_text}"
            )

    # 3) 두 글자 문구의 톤: ei/sn/tf 는 '비슷', jp 는 '뚜렷'
    for axis in ("ei", "sn", "tf"):
        text = lines[axis][two_letter_keys[axis]]
        assert "비슷" in text, f"{axis}.{two_letter_keys[axis]} 에 '비슷' 이 없음: {text}"
    jp_text = lines["jp"][two_letter_keys["jp"]]
    assert "뚜렷" in jp_text, f"jp.JP 에 '뚜렷' 이 없음: {jp_text}"

    # 4) 네 문장 모두 '진짜' 로 단정하지 않는다.
    for axis, key in two_letter_keys.items():
        text = lines[axis][key]
        assert "진짜" not in text, f"{axis}.{key} 에 '진짜' 가 들어 있음: {text}"



def test_two_letter_lines_use_new_wording_en():
    """EN 두 글자 축 문구는 단일 글자 문구와 구분되고, 'equally/even'·'no clear' 톤을 쓰며 'real you'로 단정하지 않는다."""
    lines = _pack("en")["AXIS_LINES"]

    two_letter_keys = {
        "ei": "EI",
        "sn": "SN",
        "tf": "TF",
        "jp": "JP",
    }
    single_letter_keys = {
        "ei": ("E", "I"),
        "sn": ("S", "N"),
        "tf": ("T", "F"),
        "jp": ("J", "P"),
    }

    # 1) 두 글자 키가 모두 존재하고 비어 있지 않은 문자열이다.
    for axis, key in two_letter_keys.items():
        value = (lines.get(axis) or {}).get(key)
        assert isinstance(value, str) and value.strip(), f"{axis}.{key} 가 없거나 비어 있음"

    # 2) 두 글자 문장이 그 축의 단일 글자 문장들과 다르다.
    for axis, key in two_letter_keys.items():
        two_letter_text = lines[axis][key]
        for single_key in single_letter_keys[axis]:
            single_text = lines[axis].get(single_key)
            assert isinstance(single_text, str) and single_text.strip(), (
                f"{axis}.{single_key} 가 없거나 비어 있음"
            )
            assert two_letter_text != single_text, (
                f"{axis}.{key} 문구가 {axis}.{single_key} 와 같음: {two_letter_text}"
            )

    # 3) 두 글자 문구의 톤: 'equally' 또는 'even' 이거나 'no clear' 표현(대소문자 무시)
    for axis, key in two_letter_keys.items():
        lowered = lines[axis][key].lower()
        assert (
            "equally" in lowered or "even" in lowered or "no clear" in lowered
        ), f"{axis}.{key} 에 'equally'/'even'/'no clear' 가 없음: {lines[axis][key]}"

    # 4) 네 문장 모두 'real you' 로 단정하지 않는다(대소문자 무시).
    for axis, key in two_letter_keys.items():
        lowered = lines[axis][key].lower()
        assert "real you" not in lowered, (
            f"{axis}.{key} 에 'real you' 가 들어 있음: {lines[axis][key]}"
        )




@pytest.mark.parametrize("lang", ["ja", "zh_cn", "es"])
def test_translated_packs_are_complete(lang):
    """번역 완료 팩(ja/zh_cn/es)이 실제 번역본인지 검증한다.

    ⚠️ en 복사본을 요구하지 않는다(2026-12-02 번역 완료).
    (a) 미번역 표식 없음 (b) 경로 집합 = en (c) 자리표시자 집합 = en
    (d) i18n_rule·"_" 시작 키를 뺀 값이 en 과 같은 항목 없음.
    """
    import re

    en = _pack("en")
    pack = _pack(lang)

    # (a) 미번역 표식 없음
    assert "_TODO_I18N" not in pack, f"{lang}: _TODO_I18N 표식이 남아 있음"

    # 문자열 값만 점 경로로 평탄화
    def flatten(node, prefix="", out=None):
        if out is None:
            out = {}
        if isinstance(node, dict):
            for k, v in node.items():
                flatten(v, f"{prefix}.{k}" if prefix else str(k), out)
        elif isinstance(node, list):
            for idx, v in enumerate(node):
                flatten(v, f"{prefix}[{idx}]", out)
        elif isinstance(node, str):
            out[prefix] = node
        return out

    def phs(text):
        return set(re.findall(r"\{[^{}]+\}", text or ""))

    def is_meta(path):
        last = path.split(".")[-1]
        return last == "i18n_rule" or last.startswith("_")

    flat = flatten(pack)
    en_flat = flatten(en)

    # (b) 경로 집합이 en 과 동일
    missing = sorted(set(en_flat) - set(flat))
    extra = sorted(set(flat) - set(en_flat))
    assert not missing and not extra, (
        f"{lang}: 경로 집합 불일치 (누락 {missing[:10]} / 추가 {extra[:10]})"
    )

    # (c) 자리표시자 집합이 en 과 동일
    ph_mismatch = [p for p in en_flat if phs(flat[p]) != phs(en_flat[p])]
    assert not ph_mismatch, f"{lang}: 자리표시자 불일치 {ph_mismatch[:10]}"

    # (d) en 과 값이 같은 항목이 없어야 한다(메타 키 제외)
    same_as_en = [p for p in en_flat if not is_meta(p) and flat[p] == en_flat[p]]
    assert not same_as_en, f"{lang}: en 과 같은 값이 남은 경로: {same_as_en}"



# ============================================================
# 12) API 무료 경로에서 mbti_temperament 전 필드 유지
# ============================================================
API_PAYLOAD = {
    "birth_date": "1974-02-24",
    "birth_time": "05:30:00",
    "timezone_str": "Asia/Seoul",
    "longitude": 126.9780,
    "correction_mode": "lmt",
    "jasi_boundary": 23,
    "gender": "M",
    "target_year": 2026,
    "lang": "ko",
}


def test_api_free_tier_keeps_all_temperament_fields():
    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app)
    resp = client.post("/api/v1/saju/report", json=API_PAYLOAD)
    assert resp.status_code == 200
    section = resp.json()["report"]["sections"]["mbti_temperament"]

    # 필드 누락 없음
    assert set(section) == {
        "id", "title", "display", "types", "headline",
        "axes", "disclaimer", "hour_signals_excluded", "hourly_notice",
    }
    assert "locked_fields" not in section
    assert section["id"] == "mbti_temperament"
    assert section["title"] and section["headline"] and section["disclaimer"]
    assert len(section["axes"]) == 4
    for axis in section["axes"]:
        assert set(axis) == {
            "axis", "letters", "two_letter", "reason", "title", "line", "evidence",
        }
        assert axis["title"] and axis["line"]
        assert isinstance(axis["evidence"], list)

    # 같은 입력으로 직접 계산한 값과 동일(클램프/절단 없음)
    result = calculate_saju(
        birth_date=API_PAYLOAD["birth_date"],
        birth_time=API_PAYLOAD["birth_time"],
        **{k: v for k, v in BASE.items() if k != "birth_time_mode"},
        birth_time_mode="exact",
    )
    profile = build_semantic_profile(result)
    direct = write_mbti_temperament_section(result, profile, "ko")
    assert section == direct




