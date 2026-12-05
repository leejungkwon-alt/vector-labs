# scripts/apply_gyeol_copy_ko.py
"""ko 문구 수정 시트(docs/gyeol_copy_ko_final.csv)를 ko 팩/locales 에 반영한다.

입력
  docs/gyeol_copy_ko_final.csv  (utf-8-sig, 열: no, source, key, ko_new, note)

대상 매핑
  source=pack:mbti_contrast     -> app/services/content/data/ko/mbti_contrast.json
  source=pack:mbti_temperament  -> app/services/content/data/ko/mbti_temperament.json
  source=locale                 -> frontend/src/locales/ko.json

규칙
  1) ko_new 가 빈 행은 건너뛴다.
  2) key 가 JSON 에 없거나 값이 문자열이 아니면 **오류**(새 키 생성 금지) → 전체 중단.
  3) 자리표시자({...}) 집합이 현재 값과 ko_new 에서 다르면 **오류** → 전체 중단.
  4) 현재 값 == ko_new 이면 "변경 없음"으로 센다.
  5) 파일 쓰기는 **JSON 재직렬화 금지**, 원문 텍스트 치환으로 한다.
     - 바이트로 읽고 쓰며 BOM·줄바꿈(CRLF/LF)·들여쓰기·키 순서를 그대로 유지한다.
     - `json.dumps(값, ensure_ascii=False)` 문자열이 파일에서 **정확히 1번** 나올 때만 치환.
       0번(이스케이프 형태 등) 또는 2번 이상이면 **오류** → 전체 중단.
  6) 기본은 dry-run(쓰지 않음). `--apply` 를 줄 때만 실제로 쓴다.
  7) 모든 치환이 검증을 통과했을 때만 쓴다. 하나라도 오류면 아무것도 쓰지 않는다.
  8) 적용 후 세 JSON 을 `json.load` 로 다시 읽어 문법 유효성을 확인한다.

사용법
  python scripts/apply_gyeol_copy_ko.py            # dry-run (기본, docs/gyeol_copy_ko_final.csv)
  python scripts/apply_gyeol_copy_ko.py --apply    # 실제 반영
  python scripts/apply_gyeol_copy_ko.py --input docs/gyeol_copy_ko_final2.csv          # 다른 입력
  python scripts/apply_gyeol_copy_ko.py --input docs/gyeol_copy_ko_final2.csv --apply  # 다른 입력 + 반영
"""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IN_PATH = ROOT / "docs" / "gyeol_copy_ko_final.csv"

TARGETS = {
    "pack:mbti_contrast": ROOT / "app/services/content/data/ko/mbti_contrast.json",
    "pack:mbti_temperament": ROOT / "app/services/content/data/ko/mbti_temperament.json",
    "locale": ROOT / "frontend/src/locales/ko.json",
}

PLACEHOLDER_RE = re.compile(r"\{[^{}]+\}")
TARGET_ORDER = ["pack:mbti_contrast", "pack:mbti_temperament", "locale"]


# ------------------------------------------------------------
# 유틸
# ------------------------------------------------------------
def split_dotted(key: str) -> list:
    """'A.B.C' → ['A', 'B', 'C'] (리스트 인덱스 [i] 는 지원하지 않음)."""
    return [part for part in key.split(".") if part != ""]


def lookup(node, parts: list):
    """중첩 dict 를 따라가 값과 존재 여부를 돌려준다."""
    cur = node
    for part in parts:
        if not isinstance(cur, dict) or part not in cur:
            return False, None
        cur = cur[part]
    return True, cur


def placeholders(text: str) -> set:
    """문자열 안의 {...} 집합."""
    return set(PLACEHOLDER_RE.findall(text or ""))


def js_string(value: str) -> str:
    """파일에 실제로 적힌 형태와 비교할 JSON 문자열 리터럴."""
    return json.dumps(value, ensure_ascii=False)


def read_csv_rows(path: Path) -> list:
    if not path.exists():
        raise SystemExit(f"입력 CSV 가 없습니다: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as fp:
        return list(csv.DictReader(fp))


# ------------------------------------------------------------
# 검증/계획
# ------------------------------------------------------------
def build_plan(rows: list):
    """행을 검증하고 (파일 상태, 통계, 오류목록)을 만든다."""
    stats = {"total": len(rows), "skipped": 0, "unchanged": 0, "changed": 0}
    errors = []

    # 파일별 원문 텍스트 확보(BOM 은 분리했다가 그대로 되붙인다)
    file_state = {}
    for source, path in TARGETS.items():
        raw = path.read_bytes()
        bom = raw.startswith(b"\xef\xbb\xbf")
        text = raw[3:].decode("utf-8") if bom else raw.decode("utf-8")
        file_state[path] = {
            "bom": bom,
            "text": text,
            "data": json.loads(text),
            "replacements": [],
        }

    for row in rows:
        no = (row.get("no") or "").strip()
        source = (row.get("source") or "").strip()
        key = (row.get("key") or "").strip()
        new_value = row.get("ko_new") or ""

        # 1) 빈 값 건너뛰기
        if new_value.strip() == "":
            stats["skipped"] += 1
            continue

        if source not in TARGETS:
            errors.append({"no": no, "source": source, "key": key,
                           "reason": f"알 수 없는 source: {source!r}"})
            continue

        state = file_state[TARGETS[source]]
        parts = split_dotted(key)
        exists, current = lookup(state["data"], parts)

        # 2) 키 없음 / 문자열 아님
        if not exists:
            errors.append({"no": no, "source": source, "key": key,
                           "reason": "키가 JSON 에 없음(새 키 생성 금지)"})
            continue
        if not isinstance(current, str):
            errors.append({"no": no, "source": source, "key": key,
                           "reason": f"값이 문자열이 아님({type(current).__name__})"})
            continue

        # 3) 자리표시자 집합 비교
        if placeholders(current) != placeholders(new_value):
            errors.append({
                "no": no, "source": source, "key": key,
                "reason": ("자리표시자 불일치: 현재 "
                           f"{sorted(placeholders(current))} vs 새 "
                           f"{sorted(placeholders(new_value))}"),
            })
            continue

        # 4) 변경 없음
        if current == new_value:
            stats["unchanged"] += 1
            continue

        # 5) 원문 문자열 리터럴 1회 등장 검사
        old_lit = js_string(current)
        new_lit = js_string(new_value)
        occurrences = state["text"].count(old_lit)
        if occurrences != 1:
            errors.append({
                "no": no, "source": source, "key": key,
                "reason": (f"현재 값 리터럴이 파일에서 {occurrences}회 발견(정확히 1회여야 함): "
                           f"{old_lit[:40]}…"),
            })
            continue

        state["replacements"].append({
            "no": no, "source": source, "key": key,
            "current": current, "new": new_value,
            "old_lit": old_lit, "new_lit": new_lit,
        })
        stats["changed"] += 1

    return file_state, stats, errors


def apply_replacements(file_state: dict) -> None:
    """치환 계획을 텍스트에 반영(메모리에서만)."""
    for state in file_state.values():
        text = state["text"]
        for rep in state["replacements"]:
            if text.count(rep["old_lit"]) != 1:
                raise SystemExit("내부 오류: 치환 대상 리터럴이 1회가 아님")
            text = text.replace(rep["old_lit"], rep["new_lit"], 1)
        state["new_text"] = text


def write_files(file_state: dict) -> None:
    """검증 통과한 경우에만 실제로 기록한다(BOM/줄바꿈 원형 유지)."""
    for path, state in file_state.items():
        if not state["replacements"]:
            continue
        data = state["new_text"].encode("utf-8")
        if state["bom"]:
            data = b"\xef\xbb\xbf" + data
        path.write_bytes(data)


def verify_json(file_state: dict) -> list:
    """기록 전(또는 후) JSON 문법 유효성 확인."""
    problems = []
    for path, state in file_state.items():
        text = state.get("new_text", state["text"])
        try:
            json.loads(text)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{path}: {type(exc).__name__}")
    return problems


def main(argv: list) -> int:
    do_apply = "--apply" in argv

    # --input 경로 (기본값은 기존 final.csv)
    in_path = IN_PATH
    if "--input" in argv:
        idx = argv.index("--input")
        if idx + 1 >= len(argv):
            raise SystemExit("--input 뒤에 경로가 필요합니다.")
        raw_path = Path(argv[idx + 1])
        in_path = raw_path if raw_path.is_absolute() else (ROOT / raw_path)

    rows = read_csv_rows(in_path)
    file_state, stats, errors = build_plan(rows)

    mode = "APPLY" if do_apply else "DRY-RUN"
    print(f"mode  : {mode}")
    print(f"input : {in_path}")
    print(f"rows  : {stats['total']}")
    print(f"  변경 예정 : {stats['changed']}")
    print(f"  변경 없음 : {stats['unchanged']}")
    print(f"  건너뜀(빈 ko_new) : {stats['skipped']}")
    print(f"  오류 : {len(errors)}")

    if errors:
        print("\n[오류 목록]")
        for err in errors:
            print(f"  - no={err['no']} / {err['source']} / {err['key']} -> {err['reason']}")
        print("\n오류가 있어 아무것도 쓰지 않습니다.")
        return 1

    # ---- 변경 예정 목록 ----
    print("\n[변경 예정 행]")
    for source in TARGET_ORDER:
        state = file_state[TARGETS[source]]
        for rep in state["replacements"]:
            print(f"\n  · no={rep['no']} / {rep['source']} / {rep['key']}")
            print(f"    현재 : {rep['current']}")
            print(f"    새 값: {rep['new']}")

    # 메모리 치환 + JSON 사전 검증
    apply_replacements(file_state)
    problems = verify_json(file_state)
    if problems:
        print("\n[JSON 검증 실패]")
        for problem in problems:
            print(f"  - {problem}")
        print("\n아무것도 쓰지 않습니다.")
        return 1
    print("\nJSON 검증: 3개 파일 모두 통과")

    if not do_apply:
        print("\nDRY-RUN: 파일을 쓰지 않았습니다. 실제 반영은 --apply 를 붙여 실행하세요.")
        return 0

    write_files(file_state)

    # 8) 디스크에서 다시 읽어 유효성 확인
    for path in TARGETS.values():
        json.loads(path.read_text(encoding="utf-8-sig"))

    print("\nAPPLY: 파일을 기록했습니다.")
    for source in TARGET_ORDER:
        path = TARGETS[source]
        count = len(file_state[path]["replacements"])
        if count:
            print(f"  {path.relative_to(ROOT)} : {count}건 반영")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))


