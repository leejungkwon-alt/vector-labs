"""리포지토리: SQLite/PostgreSQL 동일 동작 + 운영 가드. PG 는 SAJU_TEST_DATABASE_URL 이 있을 때만."""
import os
import re
import uuid

import pytest

from app.auth import repository as repo_mod
from app.auth.repository import PostgresRepository, Repository


def _backends():
    params = ["sqlite"]
    if os.environ.get("SAJU_TEST_DATABASE_URL"):
        params.append("postgres")
    return params


@pytest.fixture(params=_backends())
def repo(request, tmp_path):
    if request.param == "sqlite":
        r = Repository(str(tmp_path / "t.db"))
    else:
        r = PostgresRepository(os.environ["SAJU_TEST_DATABASE_URL"])

    # 테스트가 만든 사용자/구독을 추적해 종료 시 정리한다.
    # (PG 공유 테스트 DB 에 고정 이메일/유저가 남으면 다음 실행이 깨진다)
    created: list[str] = []
    tg_ids: list[str] = []
    orig_create = r.create_anonymous_user

    def _tracked_create():
        u = orig_create()
        created.append(u["id"])
        return u

    r.create_anonymous_user = _tracked_create  # type: ignore[method-assign]
    request.node._repo_created = created
    request.node._repo_tg = tg_ids

    def _cleanup():
        for uid in created:
            try:
                r.delete_user(uid)
            except Exception:
                pass
        for tg in tg_ids:
            try:
                r.delete_telegram_subscriber(tg)
            except Exception:
                pass
        r.close()

    yield r
    _cleanup()


@pytest.fixture
def unique_email():
    """매 호출마다 고유 이메일. 고정 주소는 PG 공유 DB 에서 unique 충돌을 만든다."""
    def _make(tag: str = "u") -> str:
        return f"{tag}-{uuid.uuid4().hex[:12]}@example.test"

    return _make


def test_user_profile_roundtrip(repo):
    u = repo.create_anonymous_user()
    assert u["tier"] == "free" and u["is_anonymous"] == 1
    p = repo.upsert_profile(u["id"], {"birth_date": "1990-05-05", "longitude": 127.5})
    assert p["birth_date"] == "1990-05-05" and p["longitude"] == 127.5
    p = repo.upsert_profile(u["id"], {"birth_date": "1991-01-01"})
    assert p["birth_date"] == "1991-01-01" and p["longitude"] == 126.978
    assert repo.set_tier(u["id"], "subscription")["tier"] == "subscription"


def test_addons_and_push_tokens_are_idempotent(repo):
    u = repo.create_anonymous_user()["id"]
    repo.grant_addon(u, "compatibility")
    repo.grant_addon(u, "compatibility")
    assert repo.list_addons(u) == ["compatibility"] and repo.has_addon(u, "compatibility")
    repo.register_push_token(u, "t1", "ios")
    repo.register_push_token(u, "t1", "ios")
    assert len(repo.list_push_tokens(u)) == 1
    assert repo.unregister_push_token(u, "t1") is True
    assert repo.unregister_push_token(u, "t1") is False


def test_social_link_conflict(repo):
    # 매 실행마다 고유 subject — 동일 PG DB 재실행 시 unique 제약 오염 방지
    subj = f"s-{uuid.uuid4().hex[:8]}"
    a = repo.create_anonymous_user()["id"]
    b = repo.create_anonymous_user()["id"]
    assert repo.link_social_identity(a, "google", subj)["is_anonymous"] == 0
    with pytest.raises(ValueError):
        repo.link_social_identity(b, "google", subj)


def test_social_link_stores_email(repo, unique_email):
    """link 시 email 이 저장되고, 이후 NULL 로 덮어쓰지 않는다 (SQLite/Postgres 공통)."""
    subj = f"s-{uuid.uuid4().hex[:8]}"
    email = unique_email("link")
    u = repo.create_anonymous_user()["id"]
    linked = repo.link_social_identity(u, "google", subj, email=email)
    assert linked["email"] == email
    # email 없이 다시 link 해도 기존 값 유지 (COALESCE)
    again = repo.link_social_identity(u, "google", subj, email=None)
    assert again["email"] == email


def test_backfill_user_email_only_fills_empty(repo, unique_email):
    """backfill 은 비어 있는 email 만 채운다 (스키마 변경 없음)."""
    a = repo.create_anonymous_user()["id"]
    b = repo.create_anonymous_user()["id"]
    subj_a = f"s-{uuid.uuid4().hex[:8]}"
    subj_b = f"s-{uuid.uuid4().hex[:8]}"
    keep = unique_email("keep")
    repo.link_social_identity(a, "google", subj_a)            # email 없음
    repo.link_social_identity(b, "google", subj_b, email=keep)

    assert repo.backfill_user_email(a, None)["email"] is None
    assert repo.backfill_user_email(a, "")["email"] is None
    assert repo.backfill_user_email(a, unique_email("filled"))["email"].startswith("filled-")
    assert repo.backfill_user_email(b, unique_email("other"))["email"] == keep


def test_delete_user_cascades(repo):
    u = repo.create_anonymous_user()["id"]
    repo.upsert_profile(u, {"birth_date": "1990-05-05"})
    repo.grant_addon(u, "x")
    repo.register_push_token(u, "t", "ios")
    repo.upsert_telegram_subscriber("42", u)
    assert repo.delete_user(u) is True
    assert repo.get_profile(u) is None and repo.list_addons(u) == []
    assert repo.list_push_tokens(u) == [] and repo.list_telegram_subscribers() == []
    assert repo.delete_user(u) is False


# ---- 운영 가드 ----
def test_production_without_database_is_rejected(monkeypatch):
    monkeypatch.setenv("SAJU_ENV", "production")
    monkeypatch.delenv("SAJU_DATABASE_URL", raising=False)
    monkeypatch.delenv("SAJU_AUTH_DB_PATH", raising=False)
    repo_mod.reset_repository()
    with pytest.raises(RuntimeError, match="SAJU_DATABASE_URL"):
        repo_mod.get_repository()


def test_production_with_explicit_sqlite_path_is_allowed(monkeypatch, tmp_path):
    monkeypatch.setenv("SAJU_ENV", "production")
    monkeypatch.delenv("SAJU_DATABASE_URL", raising=False)
    monkeypatch.setenv("SAJU_AUTH_DB_PATH", str(tmp_path / "vol.db"))
    repo_mod.reset_repository()
    try:
        assert isinstance(repo_mod.get_repository(), Repository)
    finally:
        repo_mod.reset_repository()


# ===========================================================================
# PostgresRepository._init_schema — 쿼리 수 축소 + 스키마 결과 동일성
#
# 운영 DB 에 접속하지 않기 위해 커넥션/풀을 가짜 객체로 바꿔 **실행되는 SQL 만 캡처**한다.
# (네트워크/시크릿 불필요. SAJU_TEST_DATABASE_URL 이 있어도 쓰지 않는다.)
# ===========================================================================
class _FakeCursor:
    def __init__(self, rows=None):
        self._rows = rows or []

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class _FakeConn:
    """psycopg 실제 연결 대역. 실행된 SQL 을 그대로 기록한다."""

    def __init__(self, existing_columns):
        # existing_columns: {(table, column)} — information_schema 조회 결과로 흉내낼 집합
        self.existing = set(existing_columns)
        self.statements = []
        # schema_meta 해시 저장값 (None 이면 최초 기동)
        self.stored_hash = None

    def execute(self, sql, params=None):
        flat = " ".join(sql.split())
        self.statements.append((flat, params))
        if flat.startswith("CREATE TABLE IF NOT EXISTS saju_schema_meta"):
            return _FakeCursor()
        if flat.startswith("SELECT value FROM saju_schema_meta"):
            return _FakeCursor([{"value": self.stored_hash}] if self.stored_hash else [])
        if flat.startswith("INSERT INTO saju_schema_meta"):
            self.stored_hash = params[1] if params else None
            return _FakeCursor()
        if "information_schema.columns" in flat:
            return _FakeCursor(
                [{"table_name": t, "column_name": c} for (t, c) in sorted(self.existing)]
            )
        # ALTER TABLE ... ADD COLUMN 이 실제로 실행되면 이후 조회에서도 존재해야 한다
        m = re.search(r"ALTER TABLE (\w+) ADD COLUMN (\w+)", flat)
        if m:
            self.existing.add((m.group(1), m.group(2)))
        return _FakeCursor()

    # `with self._pool.connection() as conn:` 형태 지원
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakePool:
    def __init__(self, conn):
        self._conn = conn

    def connection(self):
        return self._conn


def _run_init_schema(existing_columns):
    """DB 접속 없이 PostgresRepository._init_schema 만 실행하고 캡처된 커넥션을 반환."""
    repo = PostgresRepository.__new__(PostgresRepository)  # __init__ 우회(연결 안 함)
    conn = _FakeConn(existing_columns)
    repo._pool = _FakePool(conn)
    repo._init_schema()
    return conn


def _columns_of_create_statement(stmt):
    """CREATE TABLE IF NOT EXISTS <t> (...) 문에서 (table, column) 집합을 뽑는다."""
    flat = " ".join(stmt.split())
    m = re.search(r"CREATE TABLE IF NOT EXISTS (\w+)", flat)
    if not m:
        return set()
    table = m.group(1)
    body = flat[flat.index("(") + 1 : flat.rindex(")")]
    skip = {"UNIQUE", "PRIMARY", "FOREIGN", "REFERENCES", "CONSTRAINT", "CHECK"}
    cols = set()
    for part in body.split(","):
        col = part.strip().split(" ")[0]
        if not col or col.upper() in skip:
            continue
        if re.fullmatch(r"[a-z_][a-z0-9_]*", col):
            cols.add((table, col))
    return cols


def _all_expected_columns():
    """_PG_MIGRATION_COLUMNS + _SCHEMA_STATEMENTS(CREATE TABLE) 가 만드는 컬럼 전체."""
    expected = {(t, c) for t, c, _ddl in PostgresRepository._PG_MIGRATION_COLUMNS}
    for stmt in repo_mod._SCHEMA_STATEMENTS:
        expected |= _columns_of_create_statement(stmt)
    return expected




def test_pg_init_schema_uses_single_column_lookup():
    """컬럼 존재 확인은 information_schema SELECT **1회**만 (예전: 18회)."""
    conn = _run_init_schema(existing_columns=set())
    meta_queries = [s for s, _ in conn.statements if "information_schema.columns" in s]
    assert len(meta_queries) == 1, f"메타 조회가 {len(meta_queries)}회 발생: {meta_queries}"


def test_pg_init_schema_removes_duplicate_onetime_credits_check():
    """onetime_credits 확인/ALTER 가 중복되지 않는다."""
    conn = _run_init_schema(existing_columns=set())
    onetime_alters = [
        s for s, _ in conn.statements
        if "ALTER TABLE users ADD COLUMN onetime_credits" in s
    ]
    assert len(onetime_alters) == 1, onetime_alters


def test_pg_init_schema_statement_count_when_up_to_date():
    """이미 최신 스키마 + 해시 일치(=실제 재기동 대부분)일 때 문장 수: 2.

    (2026-12: schema_meta 해시 체크 도입으로 테이블 생성 보장 1 + 해시 조회 1)
    """
    repo = PostgresRepository.__new__(PostgresRepository)
    conn = _FakeConn(_all_expected_columns())
    conn.stored_hash = PostgresRepository._schema_fingerprint()
    repo._pool = _FakePool(conn)
    repo._init_schema()
    assert len(conn.statements) == 2, [s for s, _ in conn.statements]
    assert [s for s, _ in conn.statements if s.startswith("ALTER TABLE")] == []


def test_pg_init_schema_keeps_advisory_lock_and_ddl():
    """advisory lock / CREATE TABLE / 부분 유니크 인덱스 / stripe_events 는 그대로 유지."""
    conn = _run_init_schema(existing_columns=_all_expected_columns())
    joined = "\n".join(s for s, _ in conn.statements)
    assert "pg_advisory_xact_lock(7340301)" in joined
    assert joined.index("pg_advisory_xact_lock") < joined.index("CREATE TABLE IF NOT EXISTS users")
    for table in ("users", "profiles", "user_addons", "push_tokens", "purchases",
                  "telegram_subscribers", "report_unlocks", "stripe_events"):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in joined, table
    assert (
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_stripe_customer ON users(stripe_customer_id)"
        " WHERE stripe_customer_id IS NOT NULL"
    ) in joined


def test_pg_init_schema_fresh_db_creates_every_expected_column():
    """빈 DB(테이블 없음) → 마이그레이션 대상 컬럼이 모두 ALTER 로 생성된다(스키마 결과 동일)."""
    conn = _run_init_schema(existing_columns=set())
    migration_cols = {(t, c) for t, c, _ddl in PostgresRepository._PG_MIGRATION_COLUMNS}
    # CREATE TABLE 이 만드는 기본 컬럼 + 누락분 ALTER 로 결국 expected 전체가 존재하게 된다
    assert migration_cols <= conn.existing
    # CREATE TABLE 문이 정의하는 컬럼은 DDL 로 이미 보장되므로 함께 검증만 한다
    for stmt in repo_mod._SCHEMA_STATEMENTS:
        for table, col in _columns_of_create_statement(stmt):
            assert any(
                f"CREATE TABLE IF NOT EXISTS {table}" in s for s, _ in conn.statements
            )
    assert len(_all_expected_columns()) > len(migration_cols)


def test_pg_init_schema_partial_upgrade_only_alters_missing():
    """일부 컬럼만 없는 DB → 없는 컬럼만 ALTER (있던 컬럼은 건드리지 않음)."""
    existing = _all_expected_columns() - {
        ("profiles", "mbti"),
        ("users", "email"),
        ("telegram_subscribers", "language_code"),
    }
    conn = _run_init_schema(existing_columns=existing)
    alters = [s for s, _ in conn.statements if s.startswith("ALTER TABLE")]
    assert len(alters) == 3, alters
    assert any("profiles ADD COLUMN mbti" in s for s in alters)
    assert any("users ADD COLUMN email" in s for s in alters)
    assert any("telegram_subscribers ADD COLUMN language_code" in s for s in alters)


def test_pg_init_schema_metadata_query_targets_expected_tables():
    """메타 조회는 profiles/users/telegram_subscribers 만 대상으로 한다(파라미터 바인딩)."""
    conn = _run_init_schema(existing_columns=set())
    meta = [(s, p) for s, p in conn.statements if "information_schema.columns" in s][0]
    sql, params = meta
    assert "current_schema()" in sql
    assert params is not None
    assert sorted(params[0]) == ["profiles", "telegram_subscribers", "users"]
