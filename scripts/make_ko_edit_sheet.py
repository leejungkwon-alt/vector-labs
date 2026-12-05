# scripts/make_ko_edit_sheet.py
"""docs/gyeol_copy.csv 를 읽어 "ko 문장 수정용" 시트를 만든다.

입력
  docs/gyeol_copy.csv  (utf-8-sig, scripts/export_gyeol_copy.py 가 생성)

출력
  docs/gyeol_copy_ko_edit.csv  (utf-8-sig, 엑셀 한글 깨짐 방지)

출력 열
  no, source, key, ko_current, ko_new, en_reference, placeholders
  - ko_current : 현재 ko 값
  - ko_new     : **비워 둔다**(고칠 문장만 여기에 입력)
  - en_reference: 참고용 en 값
  - placeholders: ko 값의 {…} 목록(치환 자리표시자 유의용)

규칙
  - key 가 `i18n_rule` 인 행은 메타 키이므로 제외한다.
  - 정렬: 화면에 보이는 순서를 위해
      pack:mbti_temperament → pack:mbti_contrast → locale
    순으로 두고, **같은 source 안에서는 입력 CSV 의 원래 순서를 유지**한다.
  - 줄바꿈이 있는 값은 csv 모듈이 규칙대로 따옴표 처리한다(QUOTE_MINIMAL).

사용법
  python scripts/make_ko_edit_sheet.py   (리포지토리 루트에서 실행)

주의
  이 스크립트는 **읽기 전용**이다. 팩·locales·코드를 수정하지 않는다.
"""

from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IN_PATH = ROOT / "docs" / "gyeol_copy.csv"
OUT_PATH = ROOT / "docs" / "gyeol_copy_ko_edit.csv"

# 화면 표시 순서(이 순서대로 위에서 아래로 보인다)
SOURCE_ORDER = ["pack:mbti_temperament", "pack:mbti_contrast", "locale"]

EXCLUDE_KEYS = {"i18n_rule"}

OUT_FIELDS = [
    "no", "source", "key", "ko_current", "ko_new", "en_reference", "placeholders",
]


def read_source_rows(path: Path) -> list:
    """입력 CSV 를 dict 행 목록으로 읽는다."""
    if not path.exists():
        raise SystemExit(f"입력 CSV 가 없습니다: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as fp:
        return list(csv.DictReader(fp))


def sort_key(index_and_row):
    """(정렬용 키, 원래 순서) — 같은 source 안에서는 원래 순서 유지."""
    index, row = index_and_row
    source = row.get("source", "")
    try:
        order = SOURCE_ORDER.index(source)
    except ValueError:
        order = len(SOURCE_ORDER)  # 목록에 없는 source 는 맨 뒤
    return (order, index)


def build_rows(source_rows: list) -> list:
    """제외 규칙 → 정렬 → 출력 행 생성."""
    filtered = [
        (index, row)
        for index, row in enumerate(source_rows)
        if row.get("key", "") not in EXCLUDE_KEYS
    ]
    filtered.sort(key=sort_key)

    out = []
    for no, (_, row) in enumerate(filtered, start=1):
        out.append({
            "no": no,
            "source": row.get("source", ""),
            "key": row.get("key", ""),
            "ko_current": row.get("ko", ""),
            "ko_new": "",                       # 비워 둔다(사용자가 채운다)
            "en_reference": row.get("en", ""),
            "placeholders": row.get("placeholders", ""),
        })
    return out


def main() -> None:
    source_rows = read_source_rows(IN_PATH)
    rows = build_rows(source_rows)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUT_PATH.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=OUT_FIELDS, quoting=csv.QUOTE_MINIMAL)
        writer.writeheader()
        writer.writerows(rows)

    # ---- 요약 ----
    print(f"input : {IN_PATH.relative_to(ROOT)} ({len(source_rows)} rows)")
    print(f"output: {OUT_PATH.relative_to(ROOT)}")
    print(f"rows  : {len(rows)}")

    by_source = {}
    for row in rows:
        by_source[row["source"]] = by_source.get(row["source"], 0) + 1
    for source in SOURCE_ORDER:
        print(f"  {source}: {by_source.get(source, 0)}")


if __name__ == "__main__":
    main()
