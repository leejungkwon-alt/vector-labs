"""이메일 유니크 충돌 방어 테스트.

전제: 운영 DB에는 `idx_users_email` 유니크 인덱스가 **코드 밖에서** 생성되어 있다
(repository.py 의 DDL 에는 없음 — test_email_conflict.py 상단 주석 참고).
이 테스트는 그 상황을 SQLite/Postgres 양쪽에서 재현한다.

- 같은 이메일을 가진 다른 계정이 이미 있으면
  → link/backfill 은 실패하지 않고 **email 없이** 진행
  → 경고 로그 1건 (이메일 값은 로그에 없음)
- email 이 원인이 아닌 무결성 오류는 그대로 전파
"""
import logging
import uuid

import pytest

from app.auth import repository as repo_mod
from app.auth.repository import PostgresRepository, Repository


def _backends():
    import os

    params = ["sqlite"]
    if os.environ.get("SAJU_TEST_DATABASE_URL"):
        params.append("postgres")
    return params


@pytest.fixture(params=_backends())
def repo_with_email_unique(request, tmp_path):
    """users.email 에 유니크 제약을 추가한 리포지토리 (운영 상태 재현)."""
    if request.param == "sqlite":
        r = Repository(str(tmp_path / "t.db"))
        r._conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email "
            "ON users(email) WHERE email IS NOT NULL"
        )
        r._conn.commit()
    else:
        import os

        r = PostgresRepository(os.environ["SAJU_TEST_DATABASE_URL"])
        # 운영과 동일한 인덱스를 보장 (이미 있으면 no-op).
        with r._pool.connection() as conn:
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email "
                "ON users(email) WHERE email IS NOT NULL"
            )

    created: list[str] = []

    original = r.create_anonymous_user

    def _tracked():
        u = original()
        created.append(u["id"])
        return u

    r.create_anonymous_user = _tracked  # type: ignore[method-assign]

    try:
        yield r
    finally:
        for uid in created:
            try:
                r.delete_user(uid)
            except Exception:
                pass
        r.close()


def _make_email(tag: str) -> str:
    return f"{tag}-{uuid.uuid4().hex[:12]}@example.test"


def test_link_does_not_fail_on_duplicate_email(repo_with_email_unique, caplog):
    """이미 다른 계정이 쓰는 이메일로 연동해도 실패하지 않고 email 만 비운다."""
    repo = repo_with_email_unique
    email = _make_email("dup")

    owner = repo.create_anonymous_user()["id"]
    repo.link_social_identity(owner, "google", f"s-{uuid.uuid4().hex[:8]}", email=email)
    assert repo.get_user(owner)["email"] == email

    other = repo.create_anonymous_user()["id"]

    with caplog.at_level(logging.WARNING, logger="saju.auth"):
        linked = repo.link_social_identity(
            other, "apple", f"s-{uuid.uuid4().hex[:8]}", email=email
        )

    # 1) 연동은 성공 (예외 없음), is_anonymous 해제
    assert linked["is_anonymous"] == 0
    assert linked["social_provider"] == "apple"
    # 2) 이메일은 저장되지 않음(충돌 회피)
    assert linked["email"] is None
    # 3) 경고 로그 1건 + 이메일 값은 로그에 없음
    warnings = [r for r in caplog.records if "email conflict" in r.getMessage()]
    assert len(warnings) == 1
    assert email not in caplog.text


def test_link_keeps_existing_email_of_same_user(repo_with_email_unique):
    """본인 이메일과 같은 값으로 다시 link 하면 충돌이 아니다(유지)."""
    repo = repo_with_email_unique
    email = _make_email("self")
    uid = repo.create_anonymous_user()["id"]
    subj = f"s-{uuid.uuid4().hex[:8]}"

    repo.link_social_identity(uid, "google", subj, email=email)
    again = repo.link_social_identity(uid, "google", subj, email=email)
    assert again["email"] == email


def test_backfill_skips_on_duplicate_email(repo_with_email_unique, caplog):
    """백필 대상 이메일이 다른 계정 소유면 백필만 건너뛴다(로그인은 계속)."""
    repo = repo_with_email_unique
    email = _make_email("backfill")

    owner = repo.create_anonymous_user()["id"]
    repo.link_social_identity(owner, "google", f"s-{uuid.uuid4().hex[:8]}", email=email)

    target = repo.create_anonymous_user()["id"]
    repo.link_social_identity(target, "google", f"s-{uuid.uuid4().hex[:8]}")  # email 없음
    assert repo.get_user(target)["email"] is None

    with caplog.at_level(logging.WARNING, logger="saju.auth"):
        after = repo.backfill_user_email(target, email)

    assert after is not None
    assert after["email"] is None          # 백필되지 않음
    assert repo.get_user(target) is not None  # 사용자는 그대로 존재(로그인 계속)
    warnings = [r for r in caplog.records if "email conflict" in r.getMessage()]
    assert len(warnings) == 1
    assert email not in caplog.text


def test_backfill_with_free_email_still_works(repo_with_email_unique):
    """충돌이 없으면 기존대로 이메일이 채워진다."""
    repo = repo_with_email_unique
    email = _make_email("free")
    uid = repo.create_anonymous_user()["id"]
    repo.link_social_identity(uid, "google", f"s-{uuid.uuid4().hex[:8]}")
    assert repo.backfill_user_email(uid, email)["email"] == email


# ============================================================
# _is_email_conflict 판별 (SQLite / Postgres 메시지 형식)
# ============================================================

@pytest.mark.parametrize(
    "message,expected",
    [
        # SQLite
        ("UNIQUE constraint failed: users.email", True),
        # Postgres
        ('duplicate key value violates unique constraint "idx_users_email" '
         'DETAIL:  Key (email)=(x@y.z) already exists.', True),
        # email 이 아닌 유니크 위반 → 충돌 아님(그대로 전파되어야 함)
        ("UNIQUE constraint failed: users.stripe_customer_id", False),
        ('duplicate key value violates unique constraint "users_social_provider_social_subject_key"', False),
        ("UNIQUE constraint failed: telegram_subscribers.telegram_id", False),
        ("some other error", False),
    ],
)
def test_is_email_conflict(message, expected):
    assert PostgresRepository._is_email_conflict(Exception(message)) is expected
