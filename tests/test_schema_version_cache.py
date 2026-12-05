"""스키마 버전 체크(콜드 스타트 최적화) 테스트.

- 해시 동일 → 기동 쿼리 2개 이하 (테이블 생성 보장 1 + 해시 조회 1)
- 해시 다름/없음 → 전체 DDL 실행 + 해시 저장
- 부분 마이그레이션 / 동시 기동(advisory lock)
- SQLite 경로 불변
운영 DB 접속 없이 가짜 커넥션으로 실행 SQL 만 캡처한다.
"""
import re

import pytest

from app.auth import repository as repo_mod
from app.auth.repository import PostgresRepository


class _FakeCursor:
    def __init__(self, rows=None):
        self._rows = rows or []

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class _FakeConn:
    """schema_meta 저장값을 흉내내는 최소 가짜 커넥션."""

    def __init__(self, stored_hash=None, existing_columns=None):
        self.stored_hash = stored_hash
        self.existing = set(existing_columns or ())
        self.statements = []

    def execute(self, sql, params=None):
        flat = " ".join(sql.split())
        self.statements.append((flat, params))

        if flat.startswith("CREATE TABLE IF NOT EXISTS saju_schema_meta"):
            return _FakeCursor()

        if flat.startswith("SELECT value FROM saju_schema_meta"):
            return _FakeCursor(
                [{"value": self.stored_hash}] if self.stored_hash is not None else []
            )

        if "information_schema.columns" in flat:
            return _FakeCursor(
                [{"table_name": t, "column_name": c} for (t, c) in sorted(self.existing)]
            )

        if flat.startswith("INSERT INTO saju_schema_meta"):
            self.stored_hash = params[1] if params else None
            return _FakeCursor()

        m = re.search(r"ALTER TABLE (\w+) ADD COLUMN (\w+)", flat)
        if m:
            self.existing.add((m.group(1), m.group(2)))
        return _FakeCursor()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakePool:
    def __init__(self, conn):
        self._conn = conn

    def connection(self):
        return self._conn


def _run(stored_hash=None, existing_columns=None):
    repo = PostgresRepository.__new__(PostgresRepository)
    conn = _FakeConn(stored_hash, existing_columns)
    repo._pool = _FakePool(conn)
    repo._init_schema()
    return conn


def _expected_hash() -> str:
    return PostgresRepository._schema_fingerprint()


# ============================================================
# 1) 해시 동일 → 2문장 이하
# ============================================================

def test_same_hash_runs_at_most_two_statements():
    conn = _run(stored_hash=_expected_hash())
    assert len(conn.statements) <= 2, [s for s, _ in conn.statements]


def test_same_hash_is_create_table_plus_select():
    conn = _run(stored_hash=_expected_hash())
    kinds = [s for s, _ in conn.statements]
    assert kinds[0].startswith("CREATE TABLE IF NOT EXISTS saju_schema_meta")
    assert kinds[1].startswith("SELECT value FROM saju_schema_meta")
    assert len(kinds) == 2


def test_same_hash_skips_all_ddl():
    conn = _run(stored_hash=_expected_hash())
    joined = "\n".join(s for s, _ in conn.statements)
    assert "pg_advisory_xact_lock" not in joined
    assert "information_schema.columns" not in joined
    assert "ALTER TABLE" not in joined
    assert "CREATE TABLE IF NOT EXISTS users" not in joined
    assert "idx_users_stripe_customer" not in joined


def test_same_hash_does_not_rewrite_meta():
    conn = _run(stored_hash=_expected_hash())
    assert not any(s.startswith("INSERT INTO saju_schema_meta") for s, _ in conn.statements)


# ============================================================
# 2) 해시 다름/없음 → 전체 실행
# ============================================================

@pytest.mark.parametrize("stored", [None, "deadbeef" * 8])
def test_different_or_missing_hash_runs_full_schema(stored):
    conn = _run(stored_hash=stored, existing_columns=set())
    joined = "\n".join(s for s, _ in conn.statements)
    assert "pg_advisory_xact_lock(7340301)" in joined
    for table in ("users", "profiles", "user_addons", "push_tokens", "purchases",
                  "telegram_subscribers", "report_unlocks", "stripe_events"):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in joined, table
    assert "idx_users_stripe_customer" in joined
    assert "information_schema.columns" in joined


def test_full_run_saves_hash():
    conn = _run(stored_hash=None, existing_columns=set())
    assert conn.stored_hash == _expected_hash()


def test_full_run_is_idempotent_for_second_start():
    """전체 실행 후 저장된 해시로 다시 기동하면 2문장으로 끝난다."""
    first = _run(stored_hash=None, existing_columns=set())
    second = _run(stored_hash=first.stored_hash)
    assert len(second.statements) <= 2


def test_advisory_lock_taken_before_ddl_when_hash_differs():
    conn = _run(stored_hash="old", existing_columns=set())
    flat = [s for s, _ in conn.statements]
    lock_idx = next(i for i, s in enumerate(flat) if "pg_advisory_xact_lock" in s)
    ddl_idx = next(i for i, s in enumerate(flat) if s.startswith("CREATE TABLE IF NOT EXISTS users"))
    assert lock_idx < ddl_idx


# ============================================================
# 3) 부분 마이그레이션
# ============================================================

def test_partial_schema_alters_only_missing_columns():
    full = {(t, c) for t, c, _d in PostgresRepository._PG_MIGRATION_COLUMNS}
    missing = {("profiles", "mbti"), ("users", "email")}
    conn = _run(stored_hash=None, existing_columns=full - missing)
    alters = [s for s, _ in conn.statements if s.startswith("ALTER TABLE")]
    assert len(alters) == 2, alters
    assert any("profiles ADD COLUMN mbti" in s for s in alters)
    assert any("users ADD COLUMN email" in s for s in alters)


def test_partial_schema_still_saves_hash():
    full = {(t, c) for t, c, _d in PostgresRepository._PG_MIGRATION_COLUMNS}
    conn = _run(stored_hash=None, existing_columns=full - {("users", "email")})
    assert conn.stored_hash == _expected_hash()


# ============================================================
# 4) 동시 기동
# ============================================================

def test_lock_recheck_skips_work_if_other_instance_finished():
    """락 대기 사이 다른 인스턴스가 해시를 저장했다면 전체 DDL 을 반복하지 않는다.

    첫 조회에서는 없음 → 락 획득 → 재조회에서 일치 → 바로 종료.
    """
    expected = _expected_hash()

    class _RaceConn(_FakeConn):
        def __init__(self):
            super().__init__(stored_hash=None, existing_columns=set())
            self._select_calls = 0

        def execute(self, sql, params=None):
            flat = " ".join(sql.split())
            if flat.startswith("SELECT value FROM saju_schema_meta"):
                self._select_calls += 1
                self.statements.append((flat, params))
                # 2번째 조회(=락 이후)에서 다른 인스턴스가 저장한 것으로 보이게 한다
                if self._select_calls >= 2:
                    return _FakeCursor([{"value": expected}])
                return _FakeCursor()
            return super().execute(sql, params)

    repo = PostgresRepository.__new__(PostgresRepository)
    conn = _RaceConn()
    repo._pool = _FakePool(conn)
    repo._init_schema()

    joined = "\n".join(s for s, _ in conn.statements)
    assert "pg_advisory_xact_lock" in joined            # 락은 잡는다
    assert "CREATE TABLE IF NOT EXISTS users" not in joined  # 전체 DDL 은 건너뜀
    assert "information_schema.columns" not in joined


def test_concurrent_runs_with_lock_produce_same_hash():
    """두 인스턴스가 순차로 기동해도 최종 해시/문장 수가 일정하다."""
    a = _run(stored_hash=None, existing_columns=set())
    b = _run(stored_hash=a.stored_hash)
    assert a.stored_hash == b.stored_hash == _expected_hash()
    assert len(b.statements) <= 2


# ============================================================
# 5) 해시 계산 / SQLite 경로 불변
# ============================================================

def test_fingerprint_is_stable():
    assert PostgresRepository._schema_fingerprint() == PostgresRepository._schema_fingerprint()


def test_fingerprint_changes_when_ddl_list_changes(monkeypatch):
    before = PostgresRepository._schema_fingerprint()
    monkeypatch.setattr(
        PostgresRepository,
        "_PG_MIGRATION_COLUMNS",
        PostgresRepository._PG_MIGRATION_COLUMNS
        + (("users", "brand_new_col", "ALTER TABLE users ADD COLUMN brand_new_col TEXT"),),
    )
    assert PostgresRepository._schema_fingerprint() != before


def test_sqlite_init_schema_unchanged(tmp_path):
    """SQLite 경로는 schema_meta 를 쓰지 않고 기존과 동일하게 동작해야 한다."""
    r = repo_mod.Repository(str(tmp_path / "t.db"))
    try:
        tables = {
            row[0]
            for row in r._conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "users" in tables and "profiles" in tables
        assert "saju_schema_meta" not in tables  # SQLite 에는 메타 테이블을 만들지 않음
    finally:
        r.close()


