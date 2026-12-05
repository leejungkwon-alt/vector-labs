# scripts/export_gyeol_copy.py
"""결(Gyeol) 4축 MBTI 관련 문구를 번역 작업용 CSV로 내보낸다.

대상
  1) app/services/content/data/{ko,en,ja,zh_cn,es}/mbti_contrast.json
  2) app/services/content/data/{ko,en,ja,zh_cn,es}/mbti_temperament.json
  3) frontend/src/locales/{ko,en,ja,zh_cn,es}.json
     중 mbtiContrast.*, mbtiTemperament.*, 그리고 MBTI 입력 관련 키(birthInput.mbti*)

출력
  docs/gyeol_copy.csv  (utf-8-sig, 엑셀 한글 깨짐 방지)

규칙
  - 중첩 JSON 은 점 표기 경로로 펼친다(예: COMPARE_SUMMARY.none, LINK.match.headline).
    리스트는 [0], [1] 인덱스로 표기한다.
  - **문자열 값만** 행으로 만든다(숫자/불리언/None 은 제외).
  - "_" 로 시작하는 키(예: _TODO_I18N)는 행에서 제외하고, 언어별 표식은 별도 열로 기록.
  - 5개 언어 중 값이 없는 칸은 비워 두고, missing 열에 그 언어를 적는다.
  - placeholders 는 **ko 값**의 {...} 목록(ko 가 없으면 기준이 될 첫 언어).
  - ja_same_as_en 은 ja 값이 en 값과 완전히 같으면 Y(= 번역 필요).

사용법
  python scripts/export_gyeol_copy.py   (리포지토리 루트에서 실행)

주의
  이 스크립트는 **읽기 전용**이다. 팩·locales·코드를 수정하지 않고 CSV 만 새로 쓴다.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

# ------------------------------------------------------------
# 경로/상수
# ------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "app" / "services" / "content" / "data"
LOCALE_DIR = ROOT / "frontend" / "src" / "locales"
OUT_PATH = ROOT / "docs" / "gyeol_copy.csv"

LANGS = ["ko", "en", "ja", "zh_cn", "es"]
TARGET_LANG = "ja"          # ja_same_as_en 판정 대상
REFERENCE_LANG = "ko"       # placeholders 기준 언어

PACK_NAMES = ["mbti_contrast", "mbti_temperament"]

# locales 에서 뽑을 최상위 키 (mbtiContrast / mbtiTemperament 전체)
LOCALE_SECTIONS = ["mbtiContrast", "mbtiTemperament"]
# locales 의 MBTI 입력 관련 키.
#   요청서에는 "profile.mbti*" 였으나, 실제 locales 에는 profile 객체가 없고
#   MBTI 입력 문구는 birthInput.mbti* 로 들어 있다. 그대로 birthInput.mbti* 를 뽑는다.
LOCALE_MBTI_INPUT_PREFIX = "birthInput"
LOCALE_MBTI_INPUT_MATCH = "mbti"

TODO_KEY = "_TODO_I18N"

PLACEHOLDER_RE = re.compile(r"\{[^{}]+\}")

CSV_FIELDS = [
    "source", "key",
    "ko", "en", "ja", "zh_cn", "es",
    "placeholders", "ja_same_as_en", "missing", "todo_i18n",
]


# ------------------------------------------------------------
# 유틸
# ------------------------------------------------------------
def flatten(node, prefix="", out=None):
    """중첩 JSON 을 {점표기경로: 값} 으로 펼친다(리스트는 [i])."""
    if out is None:
        out = {}
    if isinstance(node, dict):
        for key, value in node.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            flatten(value, path, out)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            path = f"{prefix}[{index}]"
            flatten(value, path, out)
    else:
        out[prefix] = node
    return out


def load_json(path: Path) -> dict:
    """JSON 로드(없으면 빈 dict)."""
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8-sig") as fp:
        return json.load(fp)


def collect_placeholders(text) -> str:
    """문자열 안의 {...} 목록을 ' | ' 로 이어 붙인다(중복 제거)."""
    if not isinstance(text, str):
        return ""
    found = PLACEHOLDER_RE.findall(text)
    seen = []
    for item in found:
        if item not in seen:
            seen.append(item)
    return " | ".join(seen)


def is_todo_key(path: str) -> bool:
    """경로의 마지막 조각이 _ 로 시작하면 제외 대상."""
    last = path.split(".")[-1]
    return last.startswith("_")


def _ordered_keys(per_lang: dict) -> list:
    """키 순서: ko 기준 → en → 나머지 (ko 에만 없는 키가 뒤로 밀린다)."""
    ordered = []
    seen = set()
    for lang in [REFERENCE_LANG] + LANGS:
        for key in per_lang.get(lang, {}):
            if key in seen or is_todo_key(key):
                continue
            seen.add(key)
            ordered.append(key)
    return ordered


def _make_row(source: str, key: str, per_lang: dict, todo_text: str = "") -> dict | None:
    """(source, key) 한 행. 문자열 값이 하나도 없으면 None."""
    values = {}
    for lang in LANGS:
        value = per_lang.get(lang, {}).get(key)
        values[lang] = value if isinstance(value, str) else None

    if all(v is None for v in values.values()):
        return None

    missing = [lang for lang in LANGS if values[lang] is None]
    reference = values.get(REFERENCE_LANG)
    if reference is None:
        reference = next((values[lang] for lang in LANGS if values[lang] is not None), "")

    return {
        "source": source,
        "key": key,
        "ko": values["ko"] or "",
        "en": values["en"] or "",
        "ja": values["ja"] or "",
        "zh_cn": values["zh_cn"] or "",
        "es": values["es"] or "",
        "placeholders": collect_placeholders(reference),
        "ja_same_as_en": (
            "Y" if (values[TARGET_LANG] is not None
                    and values[TARGET_LANG] == values["en"]) else "N"
        ),
        "missing": ",".join(missing),
        "todo_i18n": todo_text,
    }


# ------------------------------------------------------------
# 소스 수집
# ------------------------------------------------------------
def collect_pack_rows(pack_name: str, rows: list) -> None:
    """팩 JSON 5개 언어를 (source, key) 로 정렬해 행을 만든다."""
    per_lang = {}
    todo_per_lang = {}
    for lang in LANGS:
        path = DATA_DIR / lang / f"{pack_name}.json"
        data = load_json(path)
        per_lang[lang] = flatten({k: v for k, v in data.items() if k != TODO_KEY})
        # _TODO_I18N 은 최상위 전용 키다(키별 표식 아님). 언어 단위로만 기록한다.
        todo = data.get(TODO_KEY)
        todo_per_lang[lang] = f"_TODO_I18N={todo}" if isinstance(todo, str) and todo else ""

    todo_text = next((todo_per_lang[lang] for lang in LANGS if todo_per_lang.get(lang)), "")

    for key in _ordered_keys(per_lang):
        row = _make_row(f"pack:{pack_name}", key, per_lang, todo_text)
        if row is not None:
            rows.append(row)


def collect_locale_rows(rows: list) -> None:
    """locales JSON 에서 지정 구역만 뽑아 행을 만든다."""
    per_lang = {}
    for lang in LANGS:
        path = LOCALE_DIR / f"{lang}.json"
        data = load_json(path)
        subset = {}
        for section in LOCALE_SECTIONS:
            if isinstance(data.get(section), dict):
                subset[section] = data[section]
        # birthInput.mbti* 만 추린다(키 이름에 mbti 가 들어간 것).
        birth = data.get(LOCALE_MBTI_INPUT_PREFIX)
        if isinstance(birth, dict):
            picked = {
                k: v for k, v in birth.items()
                if LOCALE_MBTI_INPUT_MATCH in k.lower()
            }
            if picked:
                subset[LOCALE_MBTI_INPUT_PREFIX] = picked
        per_lang[lang] = flatten(subset)

    for key in _ordered_keys(per_lang):
        row = _make_row("locale", key, per_lang)
        if row is not None:
            rows.append(row)


# ------------------------------------------------------------
# 메인
# ------------------------------------------------------------
def main() -> None:
    rows: list = []
    for pack_name in PACK_NAMES:
        collect_pack_rows(pack_name, rows)
    collect_locale_rows(rows)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUT_PATH.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=CSV_FIELDS, quoting=csv.QUOTE_MINIMAL)
        writer.writeheader()
        writer.writerows(rows)

    # ---- 요약 출력 ----
    print(f"written: {OUT_PATH.relative_to(ROOT)}")
    print(f"rows: {len(rows)}")

    by_source: dict = {}
    for row in rows:
        by_source[row["source"]] = by_source.get(row["source"], 0) + 1
    for source in sorted(by_source):
        print(f"  {source}: {by_source[source]}")

    ja_same = sum(1 for row in rows if row["ja_same_as_en"] == "Y")
    print(f"ja_same_as_en=Y: {ja_same}")

    with_missing = [row for row in rows if row["missing"]]
    print(f"missing rows: {len(with_missing)}")
    for row in with_missing:
        print(f"  - {row['source']} / {row['key']} -> missing: {row['missing']}")


if __name__ == "__main__":
    main()


