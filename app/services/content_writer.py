# app/services/content_writer.py
"""
Semantic Tags → 자연어 콘텐츠.

엔진(semantic profile)은 언어 중립.
콘텐츠는 이 writer가 언어별 팩에서 꺼내 조립.
"""
import logging
import os

from app.services.content.loader import load_labels, load_pack
from app.services.personalizer import generate_personalized_notes
from app.compliance.crisis_resources import get_crisis_resources
from app.services.visual_generator import get_daily_wallpaper_url
from app.services.variation import pick_variant, make_seed
from app.services.mbti_temperament_writer import write_mbti_temperament_section

_log = logging.getLogger(__name__)



def _select_variant_content(
    entry,
    *,
    user_id,
    birth_date,
    scope,
    discriminator,
):
    """dict면 그대로, list면 seed 기반으로 1개 선택 (Step 3 Phase C)."""
    if isinstance(entry, dict):
        return entry
    if isinstance(entry, list) and entry:
        seed = make_seed(
            user_id=user_id,
            birth_date=birth_date,
            scope=scope,
            discriminator=discriminator,
        )
        return pick_variant(entry, seed_parts=seed)
    return {}


def _personalized_addon(profile: dict, lang: str, section_name: str) -> str:
    """
    심화 섹션(love/career/wealth) 본문 뒤에 붙는 개인화 문단.
    데이터는 data/{lang}/labels.json 의 PERSONALIZATION_BLOCK.
    없는 항목은 조용히 생략.
    """
    try:
        block = load_labels(lang).get("PERSONALIZATION_BLOCK") or {}
    except KeyError:
        return ""
    if not block:
        return ""

    intensity = profile["archetype"].get("intensity", "BALANCED_CORE")
    dom = (profile.get("energy_signature", {}).get("dominant") or ["BALANCED"])[0]

    mode_field = {"love": "bond_mode", "career": "work_mode", "wealth": "money_mode"}.get(section_name)
    mode = profile.get(mode_field, "") if mode_field else ""

    parts = [
        block.get("BY_INTENSITY", {}).get(intensity, ""),
        block.get("BY_ELEMENT", {}).get(dom, ""),
        block.get("BY_MODE_SECTION", {}).get(section_name, {}).get(mode, ""),
    ]
    parts = [p for p in parts if p]
    if not parts:
        return ""

    header = block.get("HEADER", "")
    return f"\n\n[{header}]\n" + " ".join(parts)


# ============================================================
# CORE
# ============================================================
def write_core_section(profile: dict, lang: str = "en") -> dict:
    pack = load_pack(lang, "core")
    archetypes = pack.get("ARCHETYPE_CONTENT", {})
    intensity_overlays = pack.get("INTENSITY_OVERLAY", {})
    default_intensity = pack.get("DEFAULT_INTENSITY", {})

    arch_key = profile["archetype"]["key"]
    intensity_key = profile["archetype"]["intensity"]
    day_pillar = (profile.get("pillars") or {}).get("day_pillar")

    arch = archetypes.get(arch_key)
    if not arch:
        raise KeyError(f"Archetype content not found: {arch_key}")

    # 1) 일주(60) 콘텐츠 우선. 없거나 stub(빈 필드)이면 10×3 fallback.
    content = None
    content_source = "intensity_fallback"

    if isinstance(day_pillar, str) and len(day_pillar) == 2:
        try:
            candidate = load_pack(lang, f"core_pillars/{day_pillar}")
        except KeyError:
            candidate = None
        if candidate and (candidate.get("hero") or candidate.get("narrative")):
            content = candidate
            content_source = "pillar"

    if content is None:
        intensities = arch.get("intensities") or {}
        content = intensities.get(intensity_key, default_intensity)

    display_name = content.get("name") if content_source == "pillar" else arch["name"]

    # 2) intensity overlay(3개, 모든 일주 공통) 병합
    overlay = intensity_overlays.get(intensity_key, {})

    hero = content.get("hero", "")

    narrative = list(content.get("narrative", []))
    voice = overlay.get("voice")
    if voice:
        narrative = [voice] + narrative

    advice = list(content.get("advice", []))
    for extra in overlay.get("advice_addon", []):
        if extra not in advice:
            advice.append(extra)

    return {
        "id": "core",
        "title": _title(lang, "core"),
        "archetype": {
            "key": arch_key,
            "name": display_name,
            "tagline": content.get("tagline") or arch["tagline"],
            "symbol": arch["symbol"],
            "color": arch["color"],
            "element": arch["element"],
        },
        "pillar": day_pillar,
        "pillar_name": _get_pillar_display(day_pillar, lang)["name"],
        "pillar_name_traditional": _get_pillar_display(day_pillar, lang)["traditional"],
        "content_source": content_source,
        "intensity_label": _intensity_label(lang, intensity_key),
        "hero": hero,
        "narrative": narrative,
        "shadows": content.get("shadows", []),
        "advice": advice,
        "keywords": content.get("keywords", []),
        "personalized_insights": generate_personalized_notes(profile, lang),
    }


# ============================================================
# ENERGY
# ============================================================
def write_energy_section(profile: dict, lang: str = "en") -> dict:
    pack = load_pack(lang, "energy")
    content_map = pack.get("ELEMENT_CONTENT", {})
    display = pack.get("ELEMENT_DISPLAY", {})
    keywords = pack.get("ELEMENT_KEYWORDS", {})

    sig = profile["energy_signature"]
    dominant = sig.get("dominant", [])
    deficient = sig.get("deficient", [])
    missing = sig.get("missing", [])

    blocks = []
    for key in dominant:
        c = content_map.get(key, {})
        blocks.append({
            "role": "dominant",
            "signature": key,
            "name": display.get(key, key),
            "keywords": keywords.get(key, []),
            "body": c.get("on_dominant", ""),
        })
    for key in deficient:
        c = content_map.get(key, {})
        blocks.append({
            "role": "deficient",
            "signature": key,
            "name": display.get(key, key),
            "keywords": keywords.get(key, []),
            "body": c.get("on_deficient", ""),
        })
    for key in missing:
        c = content_map.get(key, {})
        blocks.append({
            "role": "missing",
            "signature": key,
            "name": display.get(key, key),
            "keywords": keywords.get(key, []),
            "body": c.get("on_missing", ""),
        })

    return {
        "id": "energy",
        "title": _title(lang, "energy"),
        "hero": _energy_hero(lang, dominant, missing, deficient),
        "percentages": sig.get("percentages", {}),
        "raw_dominant": sig.get("raw_dominant", []),
        "raw_missing": sig.get("raw_missing", []),
        "blocks": blocks,
    }


def _energy_hero(lang: str, dominant: list, missing: list, deficient: list) -> str:
    try:
        pack = load_pack(lang, "sections")
        templates = pack.get("ENERGY_HERO_TEMPLATES", {})
    except KeyError:
        templates = {}

    try:
        energy_pack = load_pack(lang, "energy")
        display = energy_pack.get("ELEMENT_DISPLAY", {})
    except KeyError:
        display = {}

    def name(sig: str) -> str:
        return display.get(sig, sig)

    balance_fallback = load_labels(lang)["BALANCE_LABEL"]

    dom = ", ".join(name(s) for s in dominant) or balance_fallback
    miss = ", ".join(name(s) for s in missing)
    defi = ", ".join(name(s) for s in deficient)

    if missing and "missing" in templates:
        return templates["missing"].format(dominant=dom, missing=miss)
    if deficient and "deficient" in templates:
        return templates["deficient"].format(dominant=dom, deficient=defi)
    return templates.get("default", "You run on {dominant}.").format(dominant=dom)


# ============================================================
# LUCKY CODE
# ============================================================
def write_lucky_code_section(profile: dict, lang: str = "en") -> dict:
    pack = load_pack(lang, "lucky_code")
    content_map = pack.get("LUCKY_CODE_CONTENT", {})
    domain_map = pack.get("LUCKY_CODE_DOMAINS", {})

    try:
        sections_pack = load_pack(lang, "sections")
        hero_tpl = sections_pack.get(
            "LUCKY_CODE_HERO_TEMPLATE",
            "Your power element is {element} — lean into it.",
        )
    except KeyError:
        hero_tpl = "Your power element is {element} — lean into it."

    try:
        energy_pack = load_pack(lang, "energy")
        element_display = energy_pack.get("ELEMENT_DISPLAY", {})
    except KeyError:
        element_display = {}

    lc = profile["lucky_code"]
    power_sig = lc["power"]
    support_sig = lc["support"]

    power = content_map.get(power_sig, {})
    support = content_map.get(support_sig, {})

    power_element = power.get("element", power_sig)
    power_domains = domain_map.get(power_sig, {})

    watch_out = [
        {"signature": s, "name": element_display.get(s, s)}
        for s in lc.get("watch_out", [])
    ]

    return {
        "id": "lucky_code",
        "title": _title(lang, "lucky_code"),
        "hero": hero_tpl.format(element=power_element),
        "power": {
            "signature": power_sig,
            "element": power_element,
            "keywords": power.get("keywords", []),
            "colors": power.get("colors", []),
            "numbers": power.get("numbers", []),
            "directions": power.get("directions", []),
            "activities": power.get("activities", []),
            "foods": power.get("foods", []),
            "practices": power.get("practices", []),
            "domains": power_domains,
        },
        "support": {
            "signature": support_sig,
            "element": support.get("element", support_sig),
            "keywords": support.get("keywords", []),
            "colors": support.get("colors", []),
            "numbers": support.get("numbers", []),
            "directions": support.get("directions", []),
        },
        "watch_out": watch_out,
        "poem": _resolve_poem(profile, lang, power_sig, content_map),
    }


# ============================================================
# HEALTH
# ============================================================
def write_health_section(profile: dict, lang: str = "en") -> dict:
    try:
        pack = load_pack(lang, "health")
        content_map = pack.get("HEALTH_CONTENT", {})
        display = pack.get("HEALTH_DISPLAY", {})
        organs_map = pack.get("ELEMENT_ORGANS", {})
    except KeyError:
        pack = {}
        content_map, display, organs_map = {}, {}, {}

    sig = profile["energy_signature"]
    dominant = sig.get("dominant", [])
    deficient = sig.get("deficient", [])
    missing = sig.get("missing", [])

    blocks = []
    for key in dominant:
        c = content_map.get(key, {})
        o = organs_map.get(key, {})
        blocks.append({
            "role": "dominant",
            "signature": key,
            "name": display.get(key, key),
            "organs": {
                "zang": o.get("zang", ""),
                "fu": o.get("fu", ""),
                "openings": o.get("openings", []),
                "emotion": o.get("emotion", ""),
            },
            "body": c.get("over_pattern", ""),
        })
    for key in (deficient + missing):
        c = content_map.get(key, {})
        o = organs_map.get(key, {})
        blocks.append({
            "role": "deficient" if key in deficient else "missing",
            "signature": key,
            "name": display.get(key, key),
            "organs": {
                "zang": o.get("zang", ""),
                "fu": o.get("fu", ""),
                "openings": o.get("openings", []),
                "emotion": o.get("emotion", ""),
            },
            "body": c.get("under_pattern", ""),
        })

    practices = []
    for key in dominant:
        c = content_map.get(key, {})
        for p in c.get("practices", []):
            if p not in practices:
                practices.append(p)
    for key in (deficient + missing):
        c = content_map.get(key, {})
        for p in c.get("practices", []):
            if p not in practices:
                practices.append(p)

    return {
        "id": "health",
        "title": _title(lang, "health"),
        "hero": _health_hero(lang, dominant, deficient, missing),
        "blocks": blocks,
        "practices": practices,
        "disclaimer": pack.get("HEALTH_DISCLAIMER", ""),
        "framework_note": pack.get("HEALTH_FRAMEWORK_NOTE", ""),
    }


def _health_hero(lang: str, dominant: list, deficient: list, missing: list) -> str:
    try:
        pack = load_pack(lang, "sections")
        templates = pack.get("HEALTH_HERO_TEMPLATES", {})
    except KeyError:
        templates = {}

    # signature → 언어별 display (성장/불꽃/대지/예리함/흐름)
    try:
        health_pack = load_pack(lang, "health")
        display = health_pack.get("HEALTH_DISPLAY", {})
    except KeyError:
        display = {}

    def name(sig: str) -> str:
        return display.get(sig, sig)

    def join(items):
        return ", ".join(name(s) for s in items)

    if missing and "missing" in templates:
        return templates["missing"].format(dominant=join(dominant), missing=join(missing))
    if deficient and "deficient" in templates:
        return templates["deficient"].format(dominant=join(dominant), deficient=join(deficient))
    return templates.get("default", "{dominant} energy shapes your body.").format(
        dominant=join(dominant) or (load_labels(lang)["BALANCE_LABEL"])
    )


# ============================================================
# MONEY / WORK / BONDS
# ============================================================
def _write_mode_section(profile: dict, lang: str, section_id: str,
                        mode_key: str) -> dict:
    pack = load_pack(lang, "sections")
    key_map = {
        "money": "MONEY_CONTENT",
        "work": "WORK_CONTENT",
        "bonds": "BONDS_CONTENT",
    }
    content_map = pack.get(key_map[section_id], {})
    content = content_map.get(mode_key, {})

    return {
        "id": section_id,
        "title": _title(lang, section_id),
        "mode": mode_key,
        "headline": content.get("headline", ""),
        "body": content.get("body", ""),
        "patterns": content.get("patterns", []),
        "compatibility": {
            "best_match": content.get("best_match", []),
            "best_reason": content.get("best_reason", ""),
            "challenging_match": content.get("challenging_match", []),
            "challenging_reason": content.get("challenging_reason", ""),
        },
        "actions": content.get("actions", []),
        "red_flags": content.get("red_flags", []),
    }


def write_money_section(profile: dict, lang: str = "en") -> dict:
    return _write_mode_section(profile, lang, "money", profile["money_mode"])


def write_work_section(profile: dict, lang: str = "en") -> dict:
    return _write_mode_section(profile, lang, "work", profile["work_mode"])


def write_bonds_section(profile: dict, lang: str = "en") -> dict:
    return _write_mode_section(profile, lang, "bonds", profile["bond_mode"])


# ============================================================
# YEAR
# ============================================================
def write_year_section(profile: dict, lang: str = "en", user_id: str | None = None) -> dict | None:
    year_theme = profile.get("year_theme")
    if not year_theme:
        return None

    pack = load_pack(lang, "year")
    theme_map = pack.get("YEAR_THEME_CONTENT", {})
    default_theme = pack.get("DEFAULT_YEAR_THEME", {})
    solar_calendar_note = pack.get("SOLAR_CALENDAR_NOTE", "")

    ten_god = year_theme.get("ten_god", "")
    raw = theme_map.get(ten_god, default_theme)
    theme = _select_variant_content(
        raw,
        user_id=user_id,
        birth_date=profile.get("birth_date"),
        scope="year",
        discriminator=str(year_theme.get("target_year")),
    )

    # ---- 생애 단계 컨텍스트 ----
    age_band = profile.get("age_band")
    life_stage_context = None
    if age_band:
        try:
            ab_pack = load_pack(lang, "age_band")
            ab_map = ab_pack.get("AGE_BAND_CONTENT", {})
        except KeyError:
            ab_map = {}
        band = ab_map.get(age_band["key"], {})
        if band:
            life_stage_context = {
                "key": age_band["key"],
                "label": band.get("label", ""),
                "headline": band.get("headline", ""),
                # 본문(note)은 생략 — age_band 섹션에서 전체 확인
            }

    return {
        "id": "year",
        "title": _title(lang, "year"),
        "target_year": year_theme.get("target_year"),
        "pillar": None,  # 평이화: 한자 기둥명 노출 방지
        **_get_pillar_display(year_theme.get("pillar"), lang),
        "pillar_name": _get_pillar_display(year_theme.get("pillar"), lang)["name"],
        "ten_god": None,  # 평이화: 영어 코드 숨김
        "name": theme["name"],
        "headline": theme["headline"],
        "body": theme["body"],
        "watch_for": theme.get("watch_for", ""),
        "lean_into": theme.get("lean_into", ""),
        "life_stage_context": life_stage_context,
        "solar_calendar_note": solar_calendar_note,
    }


# ============================================================
# MONTHLY (Step 10)
# ============================================================
def write_monthly_section(profile: dict, lang: str = "en", user_id: str | None = None) -> dict | None:
    monthly = profile.get("monthly_calendar", [])
    if not monthly:
        return None

    try:
        pack = load_pack(lang, "monthly")
        content_map = pack.get("MONTHLY_THEME_CONTENT", {})
        default_theme = pack.get("DEFAULT_MONTHLY_THEME", {})
        hero_tpl = pack.get("MONTHLY_HERO_TEMPLATE", "{year} months")
        grade_label = pack.get("GRADE_LABEL", {})
        grade_context_map = pack.get("MONTHLY_GRADE_CONTEXT", {})
    except KeyError:
        content_map, default_theme = {}, {}
        hero_tpl = "{year} months"
        grade_label = {}
        grade_context_map = {}

    year_theme = profile.get("year_theme") or {}
    target_year = year_theme.get("target_year") or ""

    items = []
    for m in monthly:
        tg = m.get("ten_god", "")
        raw = content_map.get(tg, default_theme)
        content = _select_variant_content(
            raw,
            user_id=user_id,
            birth_date=profile.get("birth_date"),
            scope="monthly",
            discriminator=f"{target_year}-{m['month_index']}",
        )
        items.append({
            "month_index": m["month_index"],
            "pillar": None,  # 평이화: 한자 노출 방지
            "pillar_name": _get_pillar_display(m["pillar"], lang)["name"],
            "pillar_name_traditional": _get_pillar_display(m["pillar"], lang)["traditional"],
            "branch": m["branch"],
            "approx_solar_month": m["approx_solar_month"],
            "ten_god": tg,
            "score": m["score"],
            "grade": m["grade"],
            "grade_label": grade_label.get(m["grade"], m["grade"]),
            "grade_context": grade_context_map.get(m["grade"], ""),
            "name": content.get("name", ""),
            "headline": content.get("headline", ""),
            "body": content.get("body", ""),
            "watch_for": content.get("watch_for", ""),
            "lean_into": content.get("lean_into", ""),
        })

    return {
        "id": "monthly",
        "title": _title(lang, "monthly"),
        "hero": hero_tpl.format(year=target_year),
        "target_year": target_year,
        "items": items,
    }


# ============================================================
# CHART (C+ Global)
# ============================================================
from app.semantic.tags import (
    ARCHETYPES as _ARCHETYPES_SRC,
    ELEMENT_SIGNATURES as _ELEM_SIG_SRC,
)
from app.engine.elements import STEM_TO_ELEMENT as _STEM_ELEM_SRC

# 유일 진실 소스(tags.py / elements.py)에서 파생
_STEM_TO_ARCH_KEY = dict(_ARCHETYPES_SRC)
_STEM_TO_ELEM_SIG = {
    stem: _ELEM_SIG_SRC[elem]
    for stem, elem in _STEM_ELEM_SRC.items()
}

def write_chart_section(profile: dict, lang: str = "en") -> dict:
    pillars = profile.get("pillars", {})
    layer_meta = load_labels(lang)["CHART_LAYER_META"]

    core_pack = load_pack(lang, "core")
    arch_content = core_pack.get("ARCHETYPE_CONTENT", {})
    try:
        energy_pack = load_pack(lang, "energy")
        elem_display = energy_pack.get("ELEMENT_DISPLAY", {})
    except KeyError:
        elem_display = {}

    sections_pack = load_pack(lang, "sections")
    pos_templates = sections_pack.get("CHART_POSITION_TEMPLATES", {})
    note_tpl = sections_pack.get("CHART_NOTE_TEMPLATE", "")

    layers = []
    for pos in ("year_pillar", "month_pillar", "day_pillar", "hour_pillar"):
        pillar = pillars.get(pos, "")
        if not isinstance(pillar, str) or len(pillar) != 2:
            continue
        stem = pillar[0]
        arch_key = _STEM_TO_ARCH_KEY.get(stem, "UNKNOWN")
        elem_sig = _STEM_TO_ELEM_SIG.get(stem, "")
        arch_meta = arch_content.get(arch_key, {})
        meta = layer_meta.get(pos, {})
        arch_name = arch_meta.get("name", arch_key)
        
        specific_name = arch_name
        if len(pillar) == 2:
            try:
                p_data = load_pack(lang, f"core_pillars/{pillar}")
                if p_data and p_data.get("name"):
                    specific_name = p_data["name"]
            except KeyError:
                pass

        narrative = pos_templates.get(pos, "{archetype}").format(archetype=specific_name)

        layers.append({
            "position": pos,
            "label": meta.get("label", pos),
            "role": meta.get("role", ""),
            "archetype": specific_name,
            "archetype_key": arch_key,
            "element": elem_display.get(elem_sig, elem_sig),
            "element_signature": elem_sig,
            "narrative": narrative,
            "is_self": pos == "day_pillar",
        })

    from collections import Counter
    counts = Counter(l["archetype_key"] for l in layers)
    notes = []
    for key, cnt in counts.items():
        if cnt < 2:
            continue
        same = [l for l in layers if l["archetype_key"] == key]
        # [버그수정] 세부 일주 이름(예: 호수 위의 등불) 대신 공통 아키타입 이름(예: 태양) 사용
        arch_name = arch_content.get(key, {}).get("name", key)
        for i in range(len(same)):
            for j in range(i + 1, len(same)):
                notes.append(
                    note_tpl.format(
                        a=same[i]["label"],
                        b=same[j]["label"],
                        archetype=arch_name,
                    )
                )

    hero = load_labels(lang)["CHART_HERO"]

    return {
        "id": "chart",
        "title": _title(lang, "chart"),
        "hero": hero,
        "layers": layers,
        "notes": notes,
    }



# ============================================================
# SINSAL (C+ Global)
# ============================================================
def write_sinsal_section(profile: dict, lang: str = "en") -> dict | None:
    raw = profile.get("special_traits_raw") or {}
    if not raw:
        return None
    try:
        pack = load_pack(lang, "sinsal")
        content_map = pack.get("SINSAL_CONTENT", {})
    except KeyError:
        return None

    code_map = {
        "도화": "MAGNETIC_DRAW", "역마": "RESTLESS_FEET", "화개": "SOLITARY_DEPTH",
        "천을귀인": "ALLY_MAGNET", "문창귀인": "SCHOLAR_MIND",
        "양인": "SHARP_EDGE", "괴강": "COMMANDER",
    }
    _sinsal_lbls = load_labels(lang)
    pos_labels = _sinsal_lbls["SINSAL_POS_LABEL"]
    pos_roles = _sinsal_lbls["SINSAL_POS_ROLE"]
    note_tpl = _sinsal_lbls["SINSAL_NOTE_TPL"]

    items = []
    for ko_name, entries in raw.items():
        code = code_map.get(ko_name)
        if not code: continue
        content = content_map.get(code)
        if not content: continue
        theme_kw = _sinsal_lbls["SINSAL_THEME_KEYWORD"].get(code, "")
        for entry in entries:
            pos = entry.get("position")
            role = pos_roles.get(pos, "")
            items.append({
                "key": code,
                "name": content.get("name", ""),
                "name_traditional": content.get("name_traditional", ""),
                "headline": content["headline"], "body": content["body"],
                "advice": content["advice"],
                "position": pos,
                "position_label": pos_labels.get(pos, pos),
                "position_role": role,
                "position_note": (
                    note_tpl.format(role=role, theme=theme_kw)
                    if role and theme_kw else ""
                ),
            })
    if not items: return None
    n = len(items)
    hero_key = "SINSAL_HERO_ONE" if n == 1 else "SINSAL_HERO_MANY"
    hero = _sinsal_lbls[hero_key].format(n=n)
    return {
        "id": "sinsal",
        "title": _title(lang, "sinsal"),
        "hero": hero,
        "items": items,
    }


# ============================================================
# AGE BAND (신규 — Step 9-B)
# ============================================================
def write_age_band_section(profile: dict, lang: str = "en") -> dict | None:
    age_band = profile.get("age_band")
    if not age_band:
        return None

    try:
        pack = load_pack(lang, "age_band")
        content_map = pack.get("AGE_BAND_CONTENT", {})
    except KeyError:
        content_map = {}

    band = content_map.get(age_band["key"], {})
    if not band:
        return None

    return {
        "id": "age_band",
        "key": age_band["key"],
        "age": age_band["age"],
        "target_year": age_band["target_year"],
        "label": band.get("label", ""),
        "headline": band.get("headline", ""),
        "body": band.get("body", ""),
        "advice": band.get("advice", []),
    }


# ============================================================
# TIMELINE
# ============================================================
def _load_timeline_themes(lang: str) -> dict:
    """언어별 timeline_themes.json 로드. 실패 시 빈 dict."""
    from pathlib import Path as _P
    import json as _j
    try:
        p = _P(__file__).resolve().parent / "content" / "data" / lang / "timeline_themes.json"
        if not p.exists():
            return {}
        with open(p, "r", encoding="utf-8") as f:
            return _j.load(f)
    except Exception:
        return {}


def _resolve_theme(d: dict, themes_pack: dict) -> dict:
    """관계(stem_relation) + 오행(stem_element) → 테마/본문/주의/실천."""
    if not themes_pack:
        return {}
    themes = themes_pack.get("THEMES", {})
    cautions = themes_pack.get("CAUTIONS", {})
    practices = themes_pack.get("PRACTICES", {})
    # 지지(branch) 우선 → 인접 대운이 다른 theme 나옴
    rel = d.get("branch_relation") or d.get("stem_relation")
    elem = d.get("branch_element") or d.get("stem_element")
    if not rel or not elem:
        return {}
    raw = (themes.get(rel) or {}).get(elem)
    if not raw:
        return {}
    # 3-variant list면 (index + index//3) % 3 (인접·5차이 모두 다름)
    if isinstance(raw, list):
        idx = int(d.get("index", 0))
        variant_idx = (idx + idx // 3) % len(raw)
        t = raw[variant_idx]
    elif isinstance(raw, dict):
        t = raw
    else:
        return {}
    # grade → severity 매핑
    grade = str(d.get("grade", "NEUTRAL"))
    severity = "neutral"
    if grade == "CHALLENGING":
        severity = "danger"
    elif grade == "CAUTION":
        severity = "warning"
    elif grade in ("FAVORABLE", "PEAK"):
        severity = "positive"

    # cautions/practices[rel]이 dict(severity별) 또는 str(하위 호환)
    idx = int(d.get("index", 0))

    def _pick(container, rel, severity):
        rel_val = container.get(rel, "")
        if not isinstance(rel_val, dict):
            return rel_val
        sev_val = rel_val.get(severity, rel_val.get("neutral", ""))
        # severity 내부가 list면 index%len으로 선택
        if isinstance(sev_val, list) and sev_val:
            return sev_val[idx % len(sev_val)]
        return sev_val if isinstance(sev_val, str) else ""

    return {
        "theme": t.get("theme", ""),
        "body": t.get("body", ""),
        "caution": _pick(cautions, rel, severity),
        "practice": _pick(practices, rel, severity),
    }


def write_timeline_section(profile: dict, lang: str = "en") -> dict:
    timeline = profile.get("daewoon_timeline", [])

    try:
        pack = load_pack(lang, "sections")
        blurbs = pack.get("TIMELINE_GRADE_BLURB", {})
    except KeyError:
        blurbs = {}

    themes_pack = _load_timeline_themes(lang)

    age_band = profile.get("age_band") or {}
    current_age = age_band.get("age")

    items = []
    for d in timeline:
        start, end = d["ages"]
        is_current = (
            current_age is not None and start <= current_age <= end
        )
        theme_info = _resolve_theme(d, themes_pack)
        items.append({
            "index": d["index"],
            "ages": [start, end],
            "pillar": None,  # 평이화: 한자 노출 방지
            "pillar_name": _get_pillar_display(d["pillar"], lang)["name"],
            "pillar_name_traditional": _get_pillar_display(d["pillar"], lang)["traditional"],
            "score": d["score"],
            "grade": d["grade"],
            "blurb": blurbs.get(d["grade"], ""),
            "theme": theme_info.get("theme", ""),
            "body": theme_info.get("body", ""),
            "caution": theme_info.get("caution", ""),
            "practice": theme_info.get("practice", ""),
            "is_current": is_current,
        })

    summary = profile.get("daewoon_summary", {})
    best = summary.get("best")
    worst = summary.get("worst")

    return {
        "id": "timeline",
        "title": _title(lang, "timeline"),
        "hero": _timeline_hero(lang, best, worst),
        "items": items,
    }


def _timeline_hero(lang: str, best: dict | None, worst: dict | None) -> str:
    try:
        pack = load_pack(lang, "sections")
        template = pack.get("TIMELINE_HERO", "")
    except KeyError:
        template = ""

    if not best or not worst or not template:
        return "Your decades, mapped."

    best_pillar_disp = _get_pillar_display(best["pillar"], lang)["name"]
    return template.format(
        best_age=best["start_age"],
        best_pillar=best_pillar_disp,
        worst_age=worst["start_age"],
    )



# ============================================================
# PREMIUM SECTIONS (Love / Career / Wealth)
# ============================================================
def write_premium_section(profile: dict, lang: str, section_name: str) -> dict | None:
    try:
        pack = load_pack(lang, section_name)
    except KeyError:
        return None
        
    arch = profile["archetype"]["key"]
    content_map = pack.get("CONTENT", {})
    content = content_map.get(arch, {"headline": "Premium feature", "body": "Analyze your chart deeply."})
    
    # 다차원 개인화 — 데이터는 data/{lang}/labels.json
    addon = _personalized_addon(profile, lang, section_name)
    final_body = content.get("body", "")
    if addon:
        final_body += addon
    
    return {
        "id": section_name,
        "title": pack.get("SECTION_TITLE", section_name.title()),
        "mode": arch,
        "headline": content.get("headline", ""),
        "body": final_body,
        "patterns": content.get("patterns", []),
        "compatibility": {
            "best_match": content.get("best_match", []),
            "best_reason": content.get("best_reason", ""),
            "challenging_match": content.get("challenging_match", []),
            "challenging_reason": content.get("challenging_reason", ""),
        },
        "actions": content.get("actions", []),
        "red_flags": content.get("red_flags", []),
    }

def write_love_section(profile: dict, lang: str = "ko") -> dict:
    return write_premium_section(profile, lang, "love")

def write_career_section(profile: dict, lang: str = "ko") -> dict:
    return write_premium_section(profile, lang, "career")

def write_wealth_section(profile: dict, lang: str = "ko") -> dict:
    return write_premium_section(profile, lang, "wealth")

# ============================================================
# COVER & SUMMARY
# ============================================================
def _build_cover(profile: dict, lang: str) -> dict:
    core = write_core_section(profile, lang)
    return {
        "archetype": core["archetype"],
        "intensity_label": core["intensity_label"],
    }


def _build_summary_cards(profile: dict, lang: str, user_id: str | None = None) -> list:
    pack = load_pack(lang, "sections")
    labels = pack.get("SUMMARY_LABELS", {})
    mode_display = pack.get("MODE_DISPLAY", {})

    try:
        energy_pack = load_pack(lang, "energy")
        element_display = energy_pack.get("ELEMENT_DISPLAY", {})
    except KeyError:
        element_display = {}

    def elem_name(sig: str) -> str:
        return element_display.get(sig, sig)

    def mode_name(mode: str) -> str:
        return mode_display.get(mode, mode.replace("THE_", "").title())

    core = write_core_section(profile, lang)

    cards = [
        {
            "label": labels.get("core", "Core"),
            "headline": core["archetype"]["name"],
            "body": core["archetype"]["tagline"],
        },
    ]

    # Energy
    energy = write_energy_section(profile, lang)
    dom_sigs = profile["energy_signature"].get("dominant", [])
    dom_names = [elem_name(s) for s in dom_sigs]
    energy_headline = " · ".join(dom_names) if dom_names else (
        load_labels(lang)["BALANCE_LABEL"]
    )
    cards.append({
        "label": labels.get("energy", "Energy"),
        "headline": energy_headline,
        "body": energy["hero"],
    })

    # Money
    money = write_money_section(profile, lang)
    cards.append({
        "label": labels.get("money", "Money Mode"),
        "headline": mode_name(money["mode"]),
        "body": money["headline"],
    })

    # Bonds
    bonds = write_bonds_section(profile, lang)
    cards.append({
        "label": labels.get("bonds", "Bonds"),
        "headline": mode_name(bonds["mode"]),
        "body": bonds["headline"],
    })

    # Year
    year = write_year_section(profile, lang, user_id=user_id)
    if year:
        cards.append({
            "label": labels.get("year", "This Year"),
            "headline": year["name"],
            "body": year["headline"],
        })

    return cards


# ============================================================
# MBTI CONTRAST (사주 × MBTI 대조)
# ============================================================
def _compare_open_note(contrast_pack: dict, open_axes: list) -> str:
    """open 축 이름을 `mbti_contrast` 팩의 `COMPARE_AXIS_NAMES` 로 채운 안내 문장.

    `mbti_temperament` 팩(AXIS_TITLES)에 의존하지 않는다.
    축 이름이 하나도 없으면 빈 문자열.
    """
    if not open_axes:
        return ""
    names_map = (contrast_pack.get("COMPARE_AXIS_NAMES") or {})
    names = [names_map.get(axis, "") for axis in open_axes]
    names = [n for n in names if n]
    if not names:
        return ""
    template = contrast_pack.get("COMPARE_OPEN_NOTE", "")
    if not template:
        return ""
    return template.format(axes=", ".join(names))


def _compare_summary_text(contrast_pack: dict, bucket) -> str:
    """bucket → COMPARE_SUMMARY 문구. bucket 이 None 이면 빈 문자열."""
    if bucket is None:
        return ""
    return (contrast_pack.get("COMPARE_SUMMARY") or {}).get(bucket, "")


def write_mbti_contrast_section(
    profile: dict,
    lang: str = "en",
    mbti: str | None = None,
    axes4_result: dict | None = None,
) -> dict | None:
    """사용자가 **직접 입력한** MBTI 와 사주 결을 대조한 카드.

    - MBTI 는 서버가 추정하지 않는다. 입력이 없으면 섹션을 만들지 않는다(None).
    - `axes4_result` 를 넘기면 **4축 비교(compare_axes)** 를 사용한다.
      넘기지 않거나 compare_axes 가 None 이면 **기존 방식(assess_contrast 기반)으로 폴백**한다.
      (폴백 시 신규 필드는 넣지 않는다)
    - 사용자 MBTI 는 axes4 판정에 쓰이지 않는다(이미 나온 axes4 결과를 읽기만 한다).
    """
    if not mbti:
        return None
    from app.semantic.contrast import assess_contrast

    pack = load_pack(lang, "mbti_contrast")
    verdict = assess_contrast(profile)

    # ---- 4축 비교 시도 (정규화 → compare_axes) ----
    normalized_mbti = str(mbti).strip().upper()
    compare = None
    if axes4_result is not None:
        try:
            from app.semantic.axes_compare import compare_axes

            compare = compare_axes(normalized_mbti, axes4_result)
        except Exception:  # noqa: BLE001 — 비교 실패는 기존 방식으로 폴백
            compare = None

    if compare is not None:
        # label: axes4 ei letters 기준
        ei = axes4_result["axes"]["ei"]
        ei_letters = ei["letters"]
        if ei_letters == ["E"]:
            label = "outward"
        elif ei_letters == ["I"]:
            label = "inward"
        else:
            label = "balanced"

        # link_key: ei status 기준 (기존 팩 키 재사용)
        ei_status = compare["axes"][0]["status"]
        link_key = {"match": "match", "differ": "contrast", "open": "balanced"}[ei_status]
        user_ei_letter = normalized_mbti[0]
    else:
        label = verdict["label"]
        link_key = _contrast_link_key(mbti, label)
        user_ei_letter = (str(mbti)[:1] or "").upper()

    axis = (pack.get("AXIS_MODULES") or {}).get(label, {})
    link = (pack.get("LINK") or {}).get(link_key, {})

    # link_body 는 사주 방향 × MBTI E/I 조합별 문구를 쓴다(방향 중립 LINK.contrast.body
    # 한 문장으로는 'inward 사주 + E' 같은 조합에서 카드 안 문장이 어긋났다).
    # 해당 조합 문구가 없거나 사주가 balanced 면 기존 LINK[link_key]["body"] 로 폴백한다.
    link_body = link.get("body", "")
    if label in ("outward", "inward"):
        variant_key = f"{label}_{'E' if user_ei_letter == 'E' else 'I'}"
        variant = (pack.get("LINK_VARIANTS") or {}).get(variant_key) or {}
        link_body = variant.get("body", link_body)

    day_stem = ((profile.get("pillars") or {}).get("day_pillar") or "")[:1]
    overlay = (pack.get("DAY_STEM_OVERLAY") or {}).get(day_stem, "")

    slots = pack.get("SLOTS") or {}
    detail_slots = [
        {
            "key": key,
            "title": slots.get(key, {}).get("title", ""),
            "body": slots.get(key, {}).get("body", ""),
        }
        for key in ("layer", "environment", "hidden", "complement")
    ]

    section = {
        "id": "mbti_contrast",
        "title": pack.get("TITLE", ""),
        "mbti": mbti,
        # ⚠️ 공식 검사가 아님을 제목 옆에서 항상 알린다.
        "mbti_style_note": pack.get("MBTI_STYLE_NOTE", ""),
        "disclaimer": pack.get("DISCLAIMER", ""),
        "label": label,
        "label_title": axis.get("label", ""),
        "summary": axis.get("body", ""),
        "link_key": link_key,
        "link_headline": link.get("headline", ""),
        "link_body": link_body,
        "day_stem_overlay": overlay,
        "hour_signals_excluded": verdict["hour_signals_excluded"],
        "hourly_notice": pack.get("HOURLY_NOTICE", "") if verdict["hour_signals_excluded"] else "",
        "out_share": verdict["out_share"],
        "detail_slots": detail_slots,
    }

    # ---- 신규 필드 (4축 비교가 성공했을 때만) ----
    if compare is not None:
        section["compare_intro"] = pack.get("COMPARE_INTRO", "")
        section["axes_compare"] = {
            "axes": [
                {
                    "axis": a["axis"],
                    "user_letter": a["user_letter"],
                    "status": a["status"],
                    "two_letter": a["two_letter"],
                }
                for a in compare["axes"]
            ],
            "sure_count": compare["sure_count"],
            "sure_match_count": compare["sure_match_count"],
            "differ_count": compare["differ_count"],
            "bucket": compare["bucket"],
            "open_axes": list(compare["open_axes"]),
        }
        section["compare_summary"] = _compare_summary_text(pack, compare["bucket"])

        # 축 이름은 mbti_contrast 팩의 COMPARE_AXIS_NAMES 를 쓴다(temperament 팩 의존 없음).
        section["compare_open_note"] = _compare_open_note(pack, compare["open_axes"])

        count_tpl = pack.get("COMPARE_COUNT", "")
        if compare["sure_count"] <= 0 or not count_tpl:
            section["compare_count"] = ""
        elif compare["sure_match_count"] <= 0:
            # 일치하는 축이 하나도 없을 때 — "{match}개" 대신 전용 문구를 쓴다.
            # COMPARE_COUNT_NONE 이 없거나 비어 있으면 기존 COMPARE_COUNT 로 폴백한다.
            none_tpl = pack.get("COMPARE_COUNT_NONE", "")
            if none_tpl:
                section["compare_count"] = none_tpl.format(sure=compare["sure_count"])
            else:
                section["compare_count"] = count_tpl.format(
                    sure=compare["sure_count"], match=compare["sure_match_count"]
                )
        else:
            section["compare_count"] = count_tpl.format(
                sure=compare["sure_count"], match=compare["sure_match_count"]
            )

    return section


def _contrast_link_key(mbti: str, label: str) -> str:
    """입력 MBTI 의 E/I 와 사주 결을 대조한 **연결 키**.

    outward=바깥으로 뻗는 결, inward=안으로 모으는 결.
      - 방향이 같으면 match
      - 어느 한쪽이 balanced 면 balanced
      - 정반대면 contrast
    MBTI 유형(4글자)을 다시 만들어내지 않고, E/I 한 축만 비교한다.
    """
    if label not in ("outward", "inward") or not mbti:
        return "balanced"
    mbti_outward = mbti[0].upper() == "E"
    saju_outward = label == "outward"
    return "match" if mbti_outward == saju_outward else "contrast"


# ============================================================
# FULL REPORT
# ============================================================
def generate_full_report(
    profile: dict,
    lang: str = "en",
    user_id: str | None = None,
    today=None,
    mbti: str | None = None,
) -> dict:
    """모든 섹션을 조립한 완성 리포트.

    `mbti` 는 사용자가 **직접 입력한** 값(없으면 None). 입력이 없으면
    `mbti_contrast` 섹션은 아예 만들지 않는다(서버는 MBTI 를 추정하지 않는다).
    """
    sections = {
        "chart": write_chart_section(profile, lang),
        "core": write_core_section(profile, lang),
        "energy": write_energy_section(profile, lang),
        "lucky_code": write_lucky_code_section(profile, lang),
        "health": write_health_section(profile, lang),
        "money": write_money_section(profile, lang),
        "work": write_work_section(profile, lang),
        "bonds": write_bonds_section(profile, lang),
        "love": write_love_section(profile, lang),
        "career": write_career_section(profile, lang),
        "wealth": write_wealth_section(profile, lang),
        "timeline": write_timeline_section(profile, lang),
    }

    year = write_year_section(profile, lang, user_id=user_id)
    if year:
        sections["year"] = year

    monthly = write_monthly_section(profile, lang, user_id=user_id)
    if monthly:
        sections["monthly"] = monthly

    sinsal = write_sinsal_section(profile, lang)
    if sinsal:
        sections["sinsal"] = sinsal

    age_band = write_age_band_section(profile, lang)
    if age_band:
        sections["age_band"] = age_band

    # 사주 기반 예상 기질: 입력 MBTI 와 무관하게 항상 붙는다(사용자 입력 미사용).
    # generate_full_report 는 (profile, lang …)만 받으므로 saju_result 를 직접 못 받는다.
    # → saju_result 가 필요한 axes4 는 profile 에서 최소 정보를 복원해 호출한다.
    # 장애 격리: 이 섹션 생성이 실패해도 나머지 리포트는 그대로 반환한다.
    # ※ 4축 판정(axes4)은 사용자 MBTI 와 무관하므로 **한 번만** 계산해
    #    mbti_temperament 와 mbti_contrast 가 함께 재사용한다(재계산 금지).
    temper_saju = _saju_result_for_temperament(profile)
    axes4_result = None
    try:
        from app.semantic.axes4 import assess_axes4

        axes4_result = assess_axes4(temper_saju, profile)
    except Exception as exc:  # noqa: BLE001 — 실패해도 나머지 리포트는 그대로
        _log.warning("axes4 assessment skipped: %s", type(exc).__name__)
        axes4_result = None

    try:
        sections["mbti_temperament"] = write_mbti_temperament_section(
            temper_saju, profile, lang
        )
    except Exception as exc:  # noqa: BLE001 — 섹션 실패가 리포트 전체를 막지 않게 한다
        # 개인정보(생년월일 등)를 로그에 남기지 않는다. 예외 타입 이름만 기록.
        _log.warning("mbti_temperament section skipped: %s", type(exc).__name__)

    # 사주×MBTI 대조: 사용자가 MBTI 를 입력했을 때만 붙는다.
    # 위에서 만든 axes4_result 를 그대로 넘긴다(재계산 없음).
    mbti_contrast = write_mbti_contrast_section(
        profile, lang, mbti=mbti, axes4_result=axes4_result
    )
    if mbti_contrast:
        sections["mbti_contrast"] = mbti_contrast

    return {
        "meta": {
            "lang": lang,
            "schema_version": "1.2",
            "tier": "preview",
            "locked_sections": [],
            "birth_time_mode": profile.get("birth_time_mode", "exact"),
            "hour_pillar_confidence": profile.get("hour_pillar_confidence", "exact"),
            "calculation_method": "weighted-sum eokbu (simplified), school-dependent",
            "calculation_method_doc": os.environ.get(
                "SAJU_CALC_DOC_URL",
                "docs/calculation-school.md",
            ),
            "region": profile.get("region"),
            "age_band": profile.get("age_band"),
            "daily_wallpaper_url": get_daily_wallpaper_url(profile),
        },
        "cover": _build_cover(profile, lang),
        "summary_cards": _build_summary_cards(profile, lang, user_id=user_id),
        "sections": sections,
        "disclaimer": _disclaimer(lang),
        "crisis_resources": get_crisis_resources(profile.get("region"), lang),
    }


def _saju_result_for_temperament(profile: dict) -> dict:
    """`profile` 만으로 axes4 가 쓰는 최소 `saju_result` 형태를 복원한다.

    axes4 는 `saju_result` 에서 다음만 쓴다.
      - pillars(year/month/day/hour)
      - hour_pillar (시각 신뢰 판정용)
      - hour_pillar_confidence
      - ten_gods (천간·지지 본기 십성 코드)
    `profile` 에는 `pillars`·`hour_pillar_confidence` 가 있으나 `ten_gods` 원본 dict 는
    없으므로, 각 기둥의 십성 코드를 엔진 함수로 다시 만들어 채운다(원본 응답에는 영향 없음).
    """
    from app.engine.elements import get_pillar_ten_gods

    pillars = profile.get("pillars") or {}
    day_stem = (pillars.get("day_pillar") or "")[:1]

    ten_gods = {}
    for key in ("year_pillar", "month_pillar", "day_pillar", "hour_pillar"):
        pillar = pillars.get(key)
        if not pillar or len(pillar) != 2:
            ten_gods[key] = None
            continue
        code = get_pillar_ten_gods(day_stem, pillar)
        if key == "day_pillar":
            code = {"stem": "ROLE_DAY_MASTER", "branch": code["branch"]}
        ten_gods[key] = code

    return {
        "year_pillar": pillars.get("year_pillar"),
        "month_pillar": pillars.get("month_pillar"),
        "day_pillar": pillars.get("day_pillar"),
        "hour_pillar": pillars.get("hour_pillar"),
        "hour_pillar_confidence": profile.get("hour_pillar_confidence", "exact"),
        "ten_gods": ten_gods,
    }


def _disclaimer(lang: str) -> str:
    try:
        pack = load_pack(lang, "sections")
        return pack.get("DISCLAIMER", "")
    except KeyError:
        return ""


# ============================================================
# HELPERS
# ============================================================
def _title(lang: str, section: str) -> str:
    pack = load_pack(lang, "sections")
    return pack.get("SECTION_TITLES", {}).get(section, section)


def _intensity_label(lang: str, intensity_key: str) -> str:
    try:
        pack = load_pack(lang, "sections")
        labels = pack.get("INTENSITY_LABELS", {})
    except KeyError:
        labels = {}
    return labels.get(intensity_key, intensity_key)


# ============================================================
# PILLAR NAME HELPER (Hanzi → 친근한 이름)
# ============================================================
def _get_pillar_display(pillar: str, lang: str) -> dict:
    """{'name': ..., 'traditional': ...} 반환. 없으면 빈 dict."""
    if not isinstance(pillar, str) or len(pillar) != 2:
        return {"name": "", "traditional": ""}
    try:
        names = load_pack(lang, "pillar_names")
    except KeyError:
        return {"name": pillar, "traditional": pillar}
    entry = names.get(pillar) or {}
    return {
        "name": entry.get("name", pillar),
        "traditional": entry.get("traditional", pillar),
    }



# ============================================================
# Phase 2: 시조 카드 해석 (Poem Card)
# ============================================================
import json as _poem_json
from functools import lru_cache as _poem_lru
from pathlib import Path as _PoemPath

_POEM_JSON_PATH = _PoemPath(__file__).resolve().parents[2] / "data" / "poems.json"


@_poem_lru(maxsize=1)
def _load_poems() -> list:
    if not _POEM_JSON_PATH.exists():
        return []
    try:
        with open(_POEM_JSON_PATH, "r", encoding="utf-8") as f:
            return _poem_json.load(f).get("poems", [])
    except Exception:
        return []



def _sig_to_yong_elem(power_sig: str, content_map: dict):
    """用神 시그니처(예: FLOW) → 한자 오행(木/火/土/金/水). 실패 시 None."""
    from app.engine.elements import ELEMENT_NAMES
    import re

    raw = (content_map.get(power_sig) or {}).get("element", "") or ""

    # 1) "흐름(Water)" → Water → 水
    m = re.search(r"\(([A-Za-z]+)\)", raw)
    if m:
        eng_map = {"wood": "木", "fire": "火", "earth": "土",
                   "metal": "金", "water": "水"}
        elem = eng_map.get(m.group(1).lower())
        if elem in ELEMENT_NAMES:
            return elem

    # 2) ELEMENT_SIGNATURES 역매핑
    try:
        from app.semantic.tags import ELEMENT_SIGNATURES
        for elem, sig in ELEMENT_SIGNATURES.items():
            if sig == power_sig and elem in ELEMENT_NAMES:
                return elem
    except Exception:
        pass

    # 3) raw가 직접 한자
    if raw in ELEMENT_NAMES:
        return raw

    # 4) fuzzy (한글/영문)
    low = raw.lower()
    for kw, elem in [
        ("water", "水"), ("flow", "水"), ("흐름", "水"), ("수", "水"),
        ("wood", "木"), ("growth", "木"), ("성장", "木"), ("목", "木"),
        ("fire", "火"), ("blaze", "火"), ("불꽃", "火"), ("화", "火"),
        ("earth", "土"), ("대지", "土"), ("토", "土"),
        ("metal", "金"), ("예리", "金"), ("금", "金"),
    ]:
        if kw in low:
            return elem
    return None

def _resolve_poem(profile: dict, lang: str, power_sig: str, content_map: dict):
    """用神 × 월건 5관계 → poems.json 매칭."""
    from app.engine.elements import (
        ELEMENT_NAMES,
        month_branch_to_season_idx,
        classify_yongsin_month_relation,
        POEM_RELATION_KR,
    )

    yong_elem = _sig_to_yong_elem(power_sig, content_map)
    if yong_elem not in ELEMENT_NAMES:
        return None
    yong_idx = ELEMENT_NAMES.index(yong_elem)

    from app.engine.elements import current_solar_term_month
    month_branch = current_solar_term_month()
    month_idx = month_branch_to_season_idx(month_branch)
    if month_idx is None:
        return None

    relation = classify_yongsin_month_relation(yong_idx, month_idx)

    poems = _load_poems()
    match = next(
        (p for p in poems
         if p.get("element_idx") == yong_idx and p.get("relation") == relation),
        None,
    )
    if not match:
        return None

    tr_all = match.get("translations", {})
    fallback_lang = "ko" if lang == "ko" else "en"
    tr = (tr_all.get(lang) or tr_all.get(fallback_lang)
          or tr_all.get("ko") or {})
    title_map = match.get("title", {})
    title = (title_map.get(lang) or title_map.get(fallback_lang)
             or title_map.get("ko") or match.get("id", ""))

    collection = []
    for _p in poems:
        if _p.get("element_idx") == yong_idx:
            tr_p = _p.get("translations", {}).get(lang) or _p.get("translations", {}).get("ko") or {}
            title_map_p = _p.get("title", {})
            collection.append({
                "id": _p["id"],
                "element": _p["element"],
                "element_idx": yong_idx,
                "relation": _p.get("relation"),
                "relation_kr": POEM_RELATION_KR.get(_p.get("relation"), ""),
                "title": title_map_p.get(lang) or title_map_p.get("ko") or _p["id"],
                "sijo_ko": _p.get("sijo_ko", ""),
                "romanization": _p.get("romanization", ""),
                "commentary": tr_p.get("commentary", ""),
                "interpretation": tr_p.get("interpretation", ""),
                "practice": tr_p.get("practice", ""),
                "keywords": _p.get("keywords", []),
                "tier": _p.get("tier", "premium"),
                "calligraphy_image": _p.get("calligraphy_image", ""),
                "wallpaper_image": _p.get("wallpaper_image", ""),
            })

    return {
        "id": match["id"],
        "element": match["element"],
        "element_idx": yong_idx,
        "relation": relation,
        "relation_kr": POEM_RELATION_KR[relation],
        "title": title,
        "poet": match.get("poet", "미상"),
        "sijo_ko": match.get("sijo_ko", ""),
        "sijo": tr.get("sijo", match.get("sijo_ko", "")),
        "romanization": match.get("romanization", ""),
        "commentary": tr.get("commentary", ""),
        "interpretation": tr.get("interpretation", ""),
        "practice": tr.get("practice", ""),
        "calligraphy_image": match.get("calligraphy_image", ""),
        "wallpaper_image": match.get("wallpaper_image", ""),
        "keywords": match.get("keywords", []),
        "tier": match.get("tier", "premium"),
        "collection": collection,
    }
