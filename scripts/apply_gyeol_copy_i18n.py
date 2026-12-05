# scripts/apply_gyeol_copy_i18n.py
"""다국어(en/ja/zh_cn/es) 문구 수정 시트를 팩·locales 에 반영한다.

기존 `scripts/apply_gyeol_copy_ko.py`(ko 전용)를 복사해 다국어용으로 확장한 것이다.
**원본 ko 스크립트는 수정하지 않는다.**

입력
  --input <csv>  (utf-8-sig)
  열: no, source, key, en, ja, zh_cn, es, ... (그 외 열은 무시)
       main 파일은 `ko_ref` 열이 있을 수 있고, patch 파일은 없을 수 있다.
       (ko_ref 는 **비교 전용**이며 절대 쓰지 않는다)

대상 매핑 (언어 L = en, ja, zh_cn, es)
  source=pack:mbti_contrast     -> app/services/content/data/{L}/mbti_contrast.json
  source=pack:mbti_temperament  -> app/services/content/data/{L}/mbti_temperament.json
  source=locale                 -> frontend/src/locales/{L}.json

규칙
  1) 빈 칸은 **그 언어만** 건너뛴다.
  2) 키가 없으면 오류(새 키 생성 금지) → 전체 중단.
  3) 자리표시자({...}) 집합이 **현재 값**과 다르면 오류 → 전체 중단.
     추가로 **ko 의 현재 값**과도 같아야 한다(ko_ref 가 있으면 ko_ref 와 비교, ko 는 읽기 전용).
  4) 파일 쓰기는 **JSON 재직렬화 금지**, 원문 텍스트 치환.
     - 바이트로 읽고 쓰며 BOM·줄바꿈(CRLF/LF)·들여쓰기·키 순서를 그대로 유지한다.
     - 현재 값 리터럴(`json.dumps(값, ensure_ascii=False)`)이 파일에 **정확히 1번**이면 그대로 치환.
     - 번역 복사본 상태라 **2번 이상**이면 오류가 아니라 **줄 단위 폴백**:
       JSON 을 파싱해 해당 **키 경로의 값**이 있는 줄을 찾아 그 줄만 치환(줄 번호 보고).
       한 줄 안에 같은 리터럴이 2번 이상이거나 후보 줄이 0/2개 이상이면 오류 → 전체 중단.
  5) 기본 dry-run. `--apply` 일 때만 쓴다. 하나라도 오류면 아무것도 쓰지 않는다.
  6) `_TODO_I18N` 은 조회/치환 대상에서 제외한다(수정 금지).
  7) 적용 후(또는 dry-run 시 예정 텍스트) JSON 을 다시 읽어 문법 유효성 확인.

사용법
  python scripts/apply_gyeol_copy_i18n.py --input docs/gyeol_copy_translate_main.csv
  python scripts/apply_gyeol_copy_i18n.py --input docs/gyeol_copy_translate_patch.csv
  python scripts/apply_gyeol_copy_i18n.py --input <csv> --apply   # 실제 반영
"""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LANGS = ["en", "ja", "zh_cn", "es"]

# source -> (pack 파일명 or None, locale 여부)
SOURCE_TO_PACK = {
    "pack:mbti_contrast": "mbti_contrast",
    "pack:mbti_temperament": "mbti_temperament",
    "locale": None,
}

PLACEHOLDER_RE = re.compile(r"\{[^{}]+\}")
TODO_KEY = "_TODO_I18N"
TARGET_ORDER = ["pack:mbti_temperament", "pack:mbti_contrast", "locale"]


# ------------------------------------------------------------
# 유틸
# ------------------------------------------------------------
def target_path(lang: str, source: str) -> Path:
    """(언어, source) → 파일 경로."""
    pack = SOURCE_TO_PACK[source]
    if pack is None:
        return ROOT / f"frontend/src/locales/{lang}.json"
    return ROOT / f"app/services/content/data/{lang}/{pack}.json"


def split_dotted(key: str) -> list:
    """'A.B.C' → ['A','B','C'] (리스트 인덱스 [i] 미지원)."""
    return [part for part in key.split(".") if part != ""]


def lookup(node, parts: list):
    """중첩 dict 따라가 (존재여부, 값)."""
    cur = node
    for part in parts:
        if not isinstance(cur, dict) or part not in cur:
            return False, None
        cur = cur[part]
    return True, cur


def placeholders(text) -> set:
    """문자열 안의 {...} 집합."""
    return set(PLACEHOLDER_RE.findall(text or ""))


def js_string(value: str) -> str:
    """파일에 적힌 형태의 JSON 문자열 리터럴."""
    return json.dumps(value, ensure_ascii=False)


def read_csv_rows(path: Path) -> list:
    if not path.exists():
        raise SystemExit(f"입력 CSV 가 없습니다: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as fp:
        return list(csv.DictReader(fp))


def line_of_key_value(text: str, parts: list, literal: str):
    """줄 단위 폴백: 키 경로의 값 리터럴이 있는 **줄 번호(1-based)** 를 찾는다.

    같은 리터럴이 파일 전체에 2번 이상 나올 때(번역 복사본 상태) 사용한다.
    """
    # 값 리터럴이 들어 있는 줄만 후보로 삼는다.
    candidates = [
        (idx, line)
        for idx, line in enumerate(text.splitlines(), start=1)
        if literal in line
    ]
    if not candidates:
        return None, "값 리터럴이 포함된 줄이 없음"

    # 마지막 키 조각이 같은 줄에 있는지로 좁힌다(예: "body": "...")
    last_key = parts[-1]
    key_token = f'"{last_key}"'
    narrowed = [(idx, line) for idx, line in candidates if key_token in line]
    pool = narrowed or candidates

    if len(pool) != 1:
        return None, f"후보 줄이 {len(pool)}개(정확히 1개여야 함)"
    idx, line = pool[0]
    if line.count(literal) != 1:
        return None, f"줄 {idx} 안에 같은 리터럴이 {line.count(literal)}번 있음"
    return idx, None


def load_state(path: Path) -> dict:
    """파일 원문/데이터/BOM 정보."""
    raw = path.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw[3:].decode("utf-8") if bom else raw.decode("utf-8")
    return {"bom": bom, "text": text, "data": json.loads(text), "replacements": []}


# ------------------------------------------------------------
# 검증/계획
# ------------------------------------------------------------
def ko_reference_value(source: str, key: str, ko_ref_cell: str) -> str | None:
    """ko 자리표시자 비교용 기준값(ko_ref 셀이 있으면 그것, 없으면 ko 파일에서 읽는다)."""
    if (ko_ref_cell or "").strip():
        return ko_ref_cell
    parts = split_dotted(key)
    path = target_path("ko", source)
    if not path.exists():
        return None
    exists, current = lookup(json.loads(path.read_text(encoding="utf-8-sig")), parts)
    return current if exists and isinstance(current, str) else None


def build_plan(rows: list):
    """행을 검증하고 (파일 상태 dict, 통계, 오류목록, 변경예정목록)을 만든다."""
    stats = {"total": len(rows), "skipped": 0, "unchanged": 0, "changed": 0}
    errors = []
    planned = []
    states = {}

    for row in rows:
        no = (row.get("no") or "").strip()
        source = (row.get("source") or "").strip()
        key = (row.get("key") or "").strip()

        if source not in SOURCE_TO_PACK:
            errors.append({"no": no, "source": source, "key": key, "lang": "-",
                           "reason": f"알 수 없는 source: {source!r}"})
            continue
        if key.split(".")[-1].startswith("_") or key == TODO_KEY:
            errors.append({"no": no, "source": source, "key": key, "lang": "-",
                           "reason": "_ 로 시작하는 키는 수정 금지(_TODO_I18N 등)"})
            continue

        parts = split_dotted(key)
        ko_value = ko_reference_value(source, key, row.get("ko_ref") or "")

        for lang in LANGS:
            new_value = row.get(lang) or ""
            # 1) 빈 칸은 그 언어만 건너뛴다
            if new_value.strip() == "":
                stats["skipped"] += 1
                continue

            path = target_path(lang, source)
            if path not in states:
                states[path] = load_state(path)
            state = states[path]

            exists, current = lookup(state["data"], parts)

            # 2) 키 없음 / 문자열 아님
            if not exists:
                errors.append({"no": no, "source": source, "key": key, "lang": lang,
                               "reason": "키가 JSON 에 없음(새 키 생성 금지)"})
                continue
            if not isinstance(current, str):
                errors.append({"no": no, "source": source, "key": key, "lang": lang,
                               "reason": f"값이 문자열이 아님({type(current).__name__})"})
                continue

            # 3) 자리표시자: 현재값와 새값, 그리고 ko 와도 같아야 한다
            if placeholders(current) != placeholders(new_value):
                errors.append({"no": no, "source": source, "key": key, "lang": lang,
                               "reason": ("자리표시자 불일치(현재 vs 새): "
                                          f"{sorted(placeholders(current))} vs "
                                          f"{sorted(placeholders(new_value))}")})
                continue
            if ko_value is not None and placeholders(ko_value) != placeholders(new_value):
                errors.append({"no": no, "source": source, "key": key, "lang": lang,
                               "reason": ("자리표시자 불일치(ko vs 새): "
                                          f"{sorted(placeholders(ko_value))} vs "
                                          f"{sorted(placeholders(new_value))}")})
                continue

            # 4) 변경 없음
            if current == new_value:
                stats["unchanged"] += 1
                continue

            old_lit = js_string(current)
            new_lit = js_string(new_value)
            occurrences = state["text"].count(old_lit)

            if occurrences == 1:
                mode = "literal"
                line_no = None
            elif occurrences >= 2:
                # 번역 복사본 상태 → 줄 단위 폴백
                line_no, why = line_of_key_value(state["text"], parts, old_lit)
                if line_no is None:
                    errors.append({"no": no, "source": source, "key": key, "lang": lang,
                                   "reason": f"리터럴 {occurrences}회 + 줄 폴백 실패: {why}"})
                    continue
                mode = "line"
            else:
                errors.append({"no": no, "source": source, "key": key, "lang": lang,
                               "reason": f"현재 값 리터럴이 파일에서 0회(이스케이프 형태?): {old_lit[:40]}…"})
                continue

            state["replacements"].append({
                "no": no, "lang": lang, "source": source, "key": key,
                "current": current, "new": new_value,
                "old_lit": old_lit, "new_lit": new_lit,
                "mode": mode, "line_no": line_no, "occurrences": occurrences,
            })
            planned.append({"no": no, "lang": lang, "source": source, "key": key,
                            "current": current, "new": new_value,
                            "mode": mode, "line_no": line_no})
            stats["changed"] += 1

    return states, stats, errors, planned


def apply_replacements(states: dict) -> None:
    """치환 계획을 텍스트에 반영(메모리에서만)."""
    for state in states.values():
        text = state["text"]
        for rep in state["replacements"]:
            if rep["mode"] == "literal":
                if text.count(rep["old_lit"]) != 1:
                    raise SystemExit("내부 오류: literal 치환 대상이 1회가 아님")
                text = text.replace(rep["old_lit"], rep["new_lit"], 1)
            else:
                # 줄 단위: 해당 줄만 1회 치환
                lines = text.splitlines(keepends=True)
                idx = rep["line_no"] - 1
                if idx < 0 or idx >= len(lines):
                    raise SystemExit("내부 오류: 줄 번호 범위 밖")
                lines[idx] = lines[idx].replace(rep["old_lit"], rep["new_lit"], 1)
                text = "".join(lines)
        state["new_text"] = text


def write_files(states: dict) -> None:
    """검증 통과 시에만 기록(BOM/줄바꿈 원형 유지)."""
    for path, state in states.items():
        if not state["replacements"]:
            continue
        data = state["new_text"].encode("utf-8")
        if state["bom"]:
            data = b"\xef\xbb\xbf" + data
        path.write_bytes(data)


def verify_json(states: dict) -> list:
    """JSON 문법 유효성 확인(예정 텍스트 또는 실제 기록본)."""
    problems = []
    for path, state in states.items():
        text = state.get("new_text", state["text"])
        try:
            json.loads(text)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{path}: {type(exc).__name__}")
    return problems


def main(argv: list) -> int:
    do_apply = "--apply" in argv

    if "--input" not in argv:
        raise SystemExit("--input <csv> 가 필요합니다.")
    idx = argv.index("--input")
    if idx + 1 >= len(argv):
        raise SystemExit("--input 뒤에 경로가 필요합니다.")
    raw_path = Path(argv[idx + 1])
    in_path = raw_path if raw_path.is_absolute() else (ROOT / raw_path)

    rows = read_csv_rows(in_path)
    states, stats, errors, planned = build_plan(rows)

    mode = "APPLY" if do_apply else "DRY-RUN"
    print(f"mode  : {mode}")
    print(f"input : {in_path}")
    print(f"rows  : {stats['total']}")
    print(f"  변경 예정 : {stats['changed']}")
    print(f"  변경 없음 : {stats['unchanged']}")
    print(f"  건너뜀(빈 칸) : {stats['skipped']}")
    print(f"  오류 : {len(errors)}")

    # 언어별 변경 예정 수
    print("\n[언어별 변경 예정 수]")
    for lang in LANGS:
        print(f"  {lang}: {sum(1 for p in planned if p['lang'] == lang)}")

    if errors:
        print("\n[오류 목록]")
        for err in errors:
            print(f"  - no={err['no']} / {err['source']} / {err['key']} / {err['lang']} -> {err['reason']}")
        print("\n오류가 있어 아무것도 쓰지 않습니다.")
        return 1

    print("\n[변경 예정 행]")
    for source in TARGET_ORDER:
        for plan in [p for p in planned if p["source"] == source]:
            where = f" (줄 {plan['line_no']} 치환)" if plan["mode"] == "line" else ""
            print(f"\n  · no={plan['no']} / {plan['source']} / {plan['key']} / {plan['lang']}{where}")
            print(f"    현재 : {plan['current']}")
            print(f"    새 값: {plan['new']}")

    apply_replacements(states)
    problems = verify_json(states)
    if problems:
        print("\n[JSON 검증 실패]")
        for problem in problems:
            print(f"  - {problem}")
        print("\n아무것도 쓰지 않습니다.")
        return 1
    print(f"\nJSON 검증: {len(states)}개 파일 모두 통과")

    if not do_apply:
        print("\nDRY-RUN: 파일을 쓰지 않았습니다. 실제 반영은 --apply 를 붙여 실행하세요.")
        return 0

    write_files(states)
    for path in states:
        json.loads(path.read_text(encoding="utf-8-sig"))

    print("\nAPPLY: 파일을 기록했습니다.")
    for path, state in states.items():
        if state["replacements"]:
            print(f"  {path.relative_to(ROOT)} : {len(state['replacements'])}건")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))




