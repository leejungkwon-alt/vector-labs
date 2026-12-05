"""
사용자 리포지토리 (SQLite / PostgreSQL).

- users: id, tier, is_anonymous, social_provider/subject, created_at
- profiles: user_id 1:1, 생년 정보 + 기본 옵션
- user_addons, push_tokens, telegram_subscribers

백엔드 선택
- SAJU_DATABASE_URL 이 있으면 PostgreSQL (Cloud SQL 등, 운영 권장)
- 없으면 SQLite (개발/테스트). 경로는 SAJU_AUTH_DB_PATH.

Cloud Run 등 컨테이너 파일시스템은 휘발성이므로 운영에서 SQLite 를
기본 경로로 쓰면 재배포마다 사용자/구독 데이터가 사라진다.
SAJU_ENV=production 이고 DATABASE_URL 도, 명시적 SAJU_AUTH_DB_PATH 도 없으면
기동 시 RuntimeError 를 낸다.

공개 API(메서드 시그니처)는 기존과 동일. SQL 은 `?` 플레이스홀더로 작성하고
PostgreSQL 백엔드에서 `%s` 로 변환한다.
"""
import os
import hashlib
import logging
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, Any
from abc import ABC, abstractmethod
from contextlib import AbstractContextManager


_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_DB_PATH = _PROJECT_ROOT / "data" / "auth.db"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


_logger = logging.getLogger("saju.auth")


def _log_email_conflict(where: str, provider: str | None, user_id: str) -> None:
    """이메일 유니크 충돌로 이메일 저장을 건너뛴 사실만 남긴다.

    ⚠️ 이메일 주소 값은 절대 로그에 쓰지 않는다(개인정보).
    """
    _logger.warning(
        "email conflict (%s): skipped storing email for user=%s provider=%s",
        where,
        user_id,
        provider or "-",
    )

# 생년월일 변경 허용 횟수 (첫 입력은 횟수에 포함하지 않음)
MAX_DOB_CHANGES = 5


class DobChangeLimitExceeded(Exception):
    """생년월일 변경 횟수 초과. 라우터에서 HTTP 응답으로 변환한다."""

    def __init__(self, message: str = (
        "생년월일은 5회까지만 변경할 수 있습니다. 변경이 필요하시면 고객센터에 문의해주세요."
    )):
        self.message = message
        super().__init__(message)


def _resolve_db_path() -> str:
    env = os.environ.get("SAJU_AUTH_DB_PATH")
    if env:
        return env
    return str(_DEFAULT_DB_PATH)


# 두 DB 에서 동일하게 동작하는 DDL (DOUBLE PRECISION 은 SQLite 에서 REAL affinity)
_SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        tier TEXT NOT NULL DEFAULT 'free',
        is_anonymous INTEGER NOT NULL DEFAULT 1,
        social_provider TEXT,
        social_subject TEXT,
        created_at TEXT NOT NULL,
          email TEXT,
        UNIQUE (social_provider, social_subject)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS profiles (
        user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        birth_date TEXT,
        birth_time TEXT,
        birth_location TEXT,
        timezone_str TEXT NOT NULL DEFAULT 'Asia/Seoul',
        longitude DOUBLE PRECISION NOT NULL DEFAULT 126.978,
        gender TEXT NOT NULL DEFAULT 'M',
        jasi_boundary INTEGER NOT NULL DEFAULT 23,
        correction_mode TEXT NOT NULL DEFAULT 'lmt',
        dob_change_count INTEGER NOT NULL DEFAULT 0,
        last_dob_change_at TEXT,
        birth_time_mode TEXT,
        mbti TEXT,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS user_addons (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        addon TEXT NOT NULL,
        granted_at TEXT NOT NULL,
        PRIMARY KEY (user_id, addon)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS push_tokens (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        token TEXT NOT NULL,
        platform TEXT NOT NULL,
        device_id TEXT,
        created_at TEXT NOT NULL,
        PRIMARY KEY (user_id, token)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS purchases (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        product_id TEXT NOT NULL,
        platform TEXT NOT NULL,
        purchased_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS telegram_subscribers (
        telegram_id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        created_at TEXT NOT NULL,
        language_code TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS report_unlocks (
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        unlock_key TEXT NOT NULL,
        unlocked_at TEXT NOT NULL,
        PRIMARY KEY (user_id, unlock_key)
    )
    """,
]


class _BaseRepository:
    """공통 비즈니스 로직. 하위 클래스가 _one/_all/_run 만 구현한다."""

    _integrity_errors: tuple = ()

    # -- 하위 클래스가 구현 --
    def _one(self, sql: str, params: tuple = ()) -> Optional[dict]:
        raise NotImplementedError

    def _all(self, sql: str, params: tuple = ()) -> list:
        raise NotImplementedError

    def _run(self, sql: str, params: tuple = ()) -> int:
        """쓰기. 영향받은 행 수 반환."""
        raise NotImplementedError

    def ping(self) -> bool:
        """DB 연결 확인 (SELECT 1). 실패 시 예외 — /ready 전용."""
        self._one("SELECT 1 AS ok")
        return True

    def close(self) -> None:
        pass

    # ---- users ----
    def create_anonymous_user(self) -> dict:
        uid = uuid.uuid4().hex
        self._run(
            "INSERT INTO users (id, tier, is_anonymous, created_at) "
            "VALUES (?, 'free', 1, ?)",
            (uid, _now_iso()),
        )
        return self.get_user(uid)

    def set_user_not_anonymous(self, user_id: str) -> None:
        self._run("UPDATE users SET is_anonymous = 0 WHERE id = ?", (user_id,))

    def get_user_by_telegram_id(self, telegram_id: str) -> Optional[dict]:
        """텔레그램 ID로 유저 정보를 정확히 조회합니다 (계정 통합용)."""
        return self._one(
            "SELECT u.* FROM users u "
            "JOIN telegram_subscribers t ON u.id = t.user_id "
            "WHERE t.telegram_id = ?",
            (telegram_id,)
        )

    def add_onetime_credit(self, user_id: str) -> None:
        """일시불 결제 시 단품 이용권(크레딧) +1 증가"""
        # 크레딧 컬럼이 없으면 추가 (마이그레이션)
        try:
            self._run("ALTER TABLE users ADD COLUMN onetime_credits INTEGER DEFAULT 0")
        except Exception:
            pass # 이미 컬럼이 있으면 무시
        self._run("UPDATE users SET onetime_credits = COALESCE(onetime_credits, 0) + 1 WHERE id = ?", (user_id,))

    def get_user(self, user_id: str) -> Optional[dict]:
        return self._expire_stars_subscription(
            self._one("SELECT * FROM users WHERE id = ?", (user_id,))
        )

    # 텔레그램 Stars 구독은 취소해도 만료 이벤트가 오지 않는다(갱신 결제만 안 올 뿐).
    # 그래서 만료일(current_period_end)이 지난 stars_ 구독은 조회 시점에 free로 내린다.
    # 갱신 결제가 약간 늦게 도착하는 경우를 위해 24시간 여유를 둔다.
    # (Lemon Squeezy는 웹훅으로, 구글 구독은 별도 흐름으로 처리하므로 여기서는 건드리지 않는다.)
    _STARS_EXPIRY_GRACE = timedelta(hours=24)

    def _expire_stars_subscription(self, user: Optional[dict]) -> Optional[dict]:
        if not user or user.get("tier") != "premium":
            return user
        sub_id = str(user.get("stripe_subscription_id") or "")
        if not sub_id.startswith("stars_"):
            return user
        end_raw = user.get("current_period_end")
        if not end_raw:
            return user
        try:
            end = datetime.fromisoformat(str(end_raw).replace("Z", "+00:00"))
        except ValueError:
            return user
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        if end + self._STARS_EXPIRY_GRACE >= datetime.now(timezone.utc):
            return user
        self.update_subscription(
            user_id=user["id"], subscription_id=sub_id,
            status="expired", current_period_end=str(end_raw), is_premium=False,
        )
        user = dict(user)
        user["tier"] = "free"
        user["subscription_status"] = "expired"
        return user

    # ---- profiles ----
    def upsert_profile(self, user_id: str, data: dict) -> dict:
        """프로필 저장. 생년월일 변경은 DB 한 문장 안에서 원자적으로 횟수를 제한한다.

        - 첫 입력(기존 birth_date 가 NULL)은 변경으로 세지 않는다.
        - birth_date 가 None 으로 들어오면 기존 값을 유지한다 (지우고 다시 넣는 우회 방지).
        - 한도 초과 시 WHERE 절이 거짓이 되어 0행이 갱신되고 DobChangeLimitExceeded 를 던진다.
        - birth_date / birth_time / birth_time_mode 는 기존 값 **보존**(COALESCE)이 기본.
          예외(우선): `birth_time_mode == "noon"` 이면 `birth_time` 을 NULL 로 저장한다
          ("시간 모름" 되돌리기 시 옛 시각이 남아 mode=noon + 시각 모순이 되는 것을 방지).
        - mbti 는 "키가 없으면 기존 값 유지, 명시적 None 이면 삭제"로 구분한다.
          (`data.get(...)` 으로 읽으면 구버전 앱의 필드 생략이 기존 값을 지운다.)
        """
        now = _now_iso()
        changed = (
            "(profiles.birth_date IS NOT NULL "
            "AND excluded.birth_date IS NOT NULL "
            "AND excluded.birth_date <> profiles.birth_date)"
        )
        mode_in = data.get("birth_time_mode")
        time_in = None if mode_in == "noon" else data.get("birth_time")
        # noon 은 COALESCE 보다 우선: "시간 모름"으로 되돌리면 옛 시각(time_in=None)을 지운다.
        # 자리표시자(?)를 늘리지 않도록 excluded.birth_time(=time_in)을 그대로 참조한다.
        time_set = (
            "birth_time = excluded.birth_time" if mode_in == "noon"
            else "birth_time = COALESCE(excluded.birth_time, profiles.birth_time)"
        )
        mbti_provided = "mbti" in data
        mbti_set_clause = (
            "mbti = excluded.mbti" if mbti_provided else "mbti = profiles.mbti"
        )
        params = [
            user_id,
            data.get("birth_date"),
            time_in,
            data.get("birth_location"),
            data.get("timezone_str", "Asia/Seoul"),
            data.get("longitude", 126.9780),
            data.get("gender", "M"),
            data.get("jasi_boundary", 23),
            data.get("correction_mode", "lmt"),
            mode_in,
            data.get("mbti"),   # 키가 없으면 None → 신규 row 만 NULL / 기존 행은 SET 절이 보존
            now,
            MAX_DOB_CHANGES,
        ]
        affected = self._run(
            f"""
            INSERT INTO profiles (
                user_id, birth_date, birth_time, birth_location,
                timezone_str, longitude, gender, jasi_boundary,
                correction_mode, dob_change_count, last_dob_change_at,
                birth_time_mode, mbti, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                birth_date = COALESCE(excluded.birth_date, profiles.birth_date),
                {time_set},
                birth_time_mode = COALESCE(excluded.birth_time_mode, profiles.birth_time_mode),
                birth_location = excluded.birth_location,
                timezone_str = excluded.timezone_str,
                longitude = excluded.longitude,
                gender = excluded.gender,
                jasi_boundary = excluded.jasi_boundary,
                correction_mode = excluded.correction_mode,
                {mbti_set_clause},
                dob_change_count = profiles.dob_change_count
                    + CASE WHEN {changed} THEN 1 ELSE 0 END,
                last_dob_change_at = CASE WHEN {changed}
                    THEN excluded.updated_at ELSE profiles.last_dob_change_at END,
                updated_at = excluded.updated_at
            WHERE NOT ({changed} AND profiles.dob_change_count >= ?)
            """,
            tuple(params),
        )

        if affected == 0:
            raise DobChangeLimitExceeded()
        return self.get_profile(user_id)



    def get_profile(self, user_id: str) -> Optional[dict]:
        return self._one("SELECT * FROM profiles WHERE user_id = ?", (user_id,))

    # ---- 소셜 링크 ----
    def find_user_by_social(self, provider: str, subject: str) -> Optional[dict]:
        return self._one(
            "SELECT * FROM users WHERE social_provider = ? AND social_subject = ?",
            (provider, subject),
        )

    def link_social_identity(
        self, user_id: str, provider: str, subject: str, email: str | None = None
    ) -> dict:
        """익명 → 소셜 승격. 다른 사용자가 이미 점유한 identity 면 ValueError.

        email 이 주어지면 저장한다(COALESCE 라서 NULL 전달 시 기존 값 유지).
        단, email 이 **다른 계정에서 이미 사용 중**이면(users.email 유니크 위반)
        연동 자체는 실패시키지 않고 email 을 제외하고 진행한다.
        (운영에서 unique 인덱스가 걸려 있어도 로그인/연동이 막히지 않게 하기 위함)
        """
        existing = self.find_user_by_social(provider, subject)
        if existing is not None and existing["id"] != user_id:
            raise ValueError(
                f"This {provider} identity is already linked to another account."
            )
        update_sql = (
            "UPDATE users SET social_provider = ?, social_subject = ?, "
            "is_anonymous = 0, email = COALESCE(?, email) WHERE id = ?"
        )
        try:
            self._run(update_sql, (provider, subject, email, user_id))
        except self._integrity_errors as e:
            if not self._is_email_conflict(e):
                raise ValueError(f"Link failed: {e}") from e
            # 이메일 충돌 → 이메일 없이 재시도 (연동은 성공시킨다)
            _log_email_conflict("link_social_identity", provider, user_id)
            self._run(update_sql, (provider, subject, None, user_id))
        return self.get_user(user_id)

    def backfill_user_email(self, user_id: str, email: str | None) -> dict | None:
        """소셜 재로그인 시 비어 있는 email 만 채운다 (2026-12 이전 데이터 백필).

        이미 값이 있으면 건드리지 않는다(COALESCE(?, email) 와 동일 규칙).
        스키마 변경 없이 UPDATE 한 문장만 실행한다.
        email 이 다른 계정에서 이미 사용 중이면 백필만 건너뛴다(로그인은 계속).
        """
        if not email:
            return self.get_user(user_id)
        try:
            self._run(
                "UPDATE users SET email = COALESCE(NULLIF(email, ''), ?) WHERE id = ?",
                (email, user_id),
            )
        except self._integrity_errors as e:
            if not self._is_email_conflict(e):
                raise
            _log_email_conflict("backfill_user_email", None, user_id)
        return self.get_user(user_id)

    @staticmethod
    def _is_email_conflict(exc: BaseException) -> bool:
        """유니크 위반이 email 컬럼 때문인지 판별한다 (SQLite/Postgres 공통).

        - SQLite: "UNIQUE constraint failed: users.email"
        - Postgres: 'duplicate key value violates unique constraint "idx_users_email"'
                    + DETAIL: Key (email)=(...)
        메시지에 email 이 등장하는지로 판단하며, **로그에는 남기지 않는다**.
        """
        text = str(exc).lower()
        return "email" in text and (
            "unique" in text or "duplicate key" in text
        )

    def delete_user(self, user_id: str) -> bool:
        """계정 및 연관 데이터(프로필, 애드온, 푸시 토큰, 텔레그램 구독) 삭제."""
        return self._run("DELETE FROM users WHERE id = ?", (user_id,)) > 0


    # ---- shared compatibility ----
    def save_shared_compatibility(self, result_data: str) -> str:
        """궁합 결과를 저장하고 고유 ID를 반환합니다."""
        import uuid
        share_id = uuid.uuid4().hex
        # 테이블이 없으면 자동 생성 (안전장치)
        try:
            self._run(
                "CREATE TABLE IF NOT EXISTS shared_compatibilities (id TEXT PRIMARY KEY, result_data TEXT NOT NULL, created_at TEXT NOT NULL)",
                (),
            )
        except Exception:
            pass
        self._run(
            "INSERT INTO shared_compatibilities (id, result_data, created_at) VALUES (?, ?, ?)",
            (share_id, result_data, _now_iso()),
        )
        return share_id

    def get_shared_compatibility(self, share_id: str) -> Optional[dict]:
        """공유된 궁합 결과를 조회합니다."""
        return self._one(
            "SELECT * FROM shared_compatibilities WHERE id = ?", (share_id,)
        )

    def set_tier(self, user_id: str, tier: str) -> dict:
        """관리/테스트용. 실제 결제 연동은 IAP 스텝에서."""
        self._run("UPDATE users SET tier = ? WHERE id = ?", (tier, user_id))
        return self.get_user(user_id)


    # ---- Stripe ----
    def get_stripe_customer_id(self, user_id: str) -> Optional[str]:
        row = self._one("SELECT stripe_customer_id FROM users WHERE id = ?", (user_id,))
        return row["stripe_customer_id"] if row else None

    def set_stripe_customer_id(self, user_id: str, customer_id: str) -> None:
        self._run("UPDATE users SET stripe_customer_id = ? WHERE id = ?", (customer_id, user_id))

    def get_onetime_credits(self, user_id: str) -> int:
        """유저의 1회 이용권(크레딧) 잔액을 조회합니다."""
        row = self._one("SELECT onetime_credits FROM users WHERE id = ?", (user_id,))
        return row["onetime_credits"] if row and row["onetime_credits"] else 0

    def deduct_onetime_credit(self, user_id: str) -> bool:
        """1회 이용권을 1개 차감합니다. 차감 성공 시 True 반환"""
        updated = self._run(
            "UPDATE users SET onetime_credits = onetime_credits - 1 WHERE id = ? AND onetime_credits > 0",
            (user_id,)
        )
        return updated > 0

    # ---- report unlocks (1회권: 같은 사람 + 같은 해는 다시 열어도 차감 없음) ----
    def has_report_unlock(self, user_id: str, unlock_key: str) -> bool:
        row = self._one(
            "SELECT 1 AS ok FROM report_unlocks WHERE user_id = ? AND unlock_key = ?",
            (user_id, unlock_key),
        )
        return row is not None

    def list_report_unlock_years(self, user_id: str) -> list:
        """열려 있는 리포트의 연도 목록(내림차순). 열람 키는 "<연도>:<해시>" 형식."""
        rows = self._all(
            "SELECT unlock_key FROM report_unlocks WHERE user_id = ?", (user_id,)
        )
        years = set()
        for r in rows:
            head = str(r["unlock_key"]).split(":", 1)[0]
            if head.isdigit():
                years.add(int(head))
        return sorted(years, reverse=True)

    def unlock_report_with_credit(self, user_id: str, unlock_key: str) -> str:
        """
        1회권으로 리포트를 연다.
        - "already": 이미 열린 리포트 (크레딧 차감 없음)
        - "credit" : 이번에 크레딧 1개를 차감하고 열림 (열람 기록 저장)
        - "none"   : 열려 있지 않고 크레딧도 없음
        """
        if self.has_report_unlock(user_id, unlock_key):
            return "already"
        if not self.deduct_onetime_credit(user_id):
            return "none"
        try:
            inserted = self._run(
                "INSERT INTO report_unlocks (user_id, unlock_key, unlocked_at) "
                "VALUES (?, ?, ?) ON CONFLICT (user_id, unlock_key) DO NOTHING",
                (user_id, unlock_key, _now_iso()),
            )
        except Exception:
            # 기록 저장 실패 시 차감한 크레딧을 되돌린다 (크레딧만 사라지는 일 방지)
            self.add_onetime_credit(user_id)
            raise
        if inserted == 0:
            # 동시에 들어온 다른 요청이 먼저 열었음 → 이번 차감은 되돌린다
            self.add_onetime_credit(user_id)
            return "already"
        return "credit"

    def update_subscription(self, user_id: str, *, subscription_id: Optional[str],
                            status: str, current_period_end: Optional[str], is_premium: bool) -> None:
        self._run(
            "UPDATE users SET tier = ?, stripe_subscription_id = ?, "
            "subscription_status = ?, current_period_end = ? WHERE id = ?",
            ("premium" if is_premium else "free", subscription_id, status, current_period_end, user_id),
        )

    def record_stripe_event(self, event_id: str, event_type: str) -> bool:
        inserted = self._run(
            "INSERT INTO stripe_events (id, type, processed_at) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
            (event_id, event_type, _now_iso()),
        )
        return inserted > 0

    # ---- add-ons ----
    # `compatibility` 애드온에서 사용 중(궁합 접근 게이트). 심화 리포트(deep_report)
    # 애드온 경로는 2026-11 에 제거되었고 1회권은 크레딧 모델로 단일화되었다.
    # 테이블/행은 삭제하지 않는다(운영 데이터 보존, 과거 deep_report 행은 무시됨).
    def grant_addon(self, user_id: str, addon: str) -> None:
        """1회성 애드온 부여 (idempotent)."""
        self._run(
            "INSERT INTO user_addons (user_id, addon, granted_at) "
            "VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
            (user_id, addon, _now_iso()),
        )

    def has_addon(self, user_id: str, addon: str) -> bool:
        row = self._one(
            "SELECT 1 AS ok FROM user_addons WHERE user_id = ? AND addon = ?",
            (user_id, addon),
        )
        return row is not None

    def list_addons(self, user_id: str) -> list:
        rows = self._all(
            "SELECT addon FROM user_addons WHERE user_id = ? ORDER BY granted_at",
            (user_id,),
        )
        return [r["addon"] for r in rows]

    # ---- purchases ----
    def log_purchase(
        self, user_id: str, product_id: str, platform: str, purchase_id: Optional[str] = None
    ) -> dict:
        """구매 내역 기록. purchase_id가 주어지면 멱등적(ON CONFLICT DO NOTHING)으로 삽입."""
        pid = purchase_id or uuid.uuid4().hex
        self._run(
            "INSERT INTO purchases (id, user_id, product_id, platform, purchased_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO NOTHING",
            (pid, user_id, product_id, platform, _now_iso()),
        )
        return self._one("SELECT * FROM purchases WHERE id = ?", (pid,))

    def add_onetime_purchase_idempotent(
        self, user_id: str, order_id: str, platform: str = "lemon_squeezy",
        product_id: str = "lemon_onetime",
    ) -> bool:
        """
        1회권 구매 원자적 멱등 처리:
        동일 purchase_id(lemon_order_{order_id})가 이미 purchases에 존재하면
        중복 크레딧을 지급하지 않고 False 반환.
        신규 주문이면 purchases 기록 및 onetime_credits +1 증가 후 True 반환.
        """
        purchase_id = f"lemon_order_{order_id}" if not str(order_id).startswith("lemon_") else str(order_id)
        
        # 1. purchases에 삽입 시도 (idempotency anchor)
        inserted = self._run(
            "INSERT INTO purchases (id, user_id, product_id, platform, purchased_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO NOTHING",
            (purchase_id, user_id, product_id, platform, _now_iso()),
        )
        if inserted == 0:
            # 이미 처리된 주문 (중복 웹훅)
            return False

        # 2. 신규 주문에 한해서만 크레딧 +1 증가
        try:
            self.add_onetime_credit(user_id)
        except Exception:
            # 크레딧 지급 실패 시 구매 기록을 되돌려 재시도가 가능하게 함
            self._run("DELETE FROM purchases WHERE id = ?", (purchase_id,))
            raise
        return True

    def record_purchase_once(
        self, user_id: str, product_id: str, platform: str, purchase_id: str
    ) -> bool:
        """결제 1건을 멱등적으로 기록. 새로 기록했으면 True, 이미 있던 결제면 False."""
        inserted = self._run(
            "INSERT INTO purchases (id, user_id, product_id, platform, purchased_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO NOTHING",
            (purchase_id, user_id, product_id, platform, _now_iso()),
        )
        return inserted != 0

    def delete_purchase(self, purchase_id: str) -> None:
        """지급 처리에 실패했을 때 기록을 되돌려 재시도가 가능하게 한다."""
        self._run("DELETE FROM purchases WHERE id = ?", (purchase_id,))

    def list_purchases(self, user_id: str) -> list:
        return self._all(
            "SELECT * FROM purchases WHERE user_id = ? ORDER BY purchased_at DESC",
            (user_id,),
        )

    # ---- push tokens ----
    def register_push_token(
        self, user_id: str, token: str, platform: str, device_id: Optional[str] = None
    ) -> None:
        """다기기 지원. (user_id, token) PK — 같은 토큰 중복 등록 무시."""
        self._run(
            "INSERT INTO push_tokens (user_id, token, platform, device_id, created_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
            (user_id, token, platform, device_id, _now_iso()),
        )

    def unregister_push_token(self, user_id: str, token: str) -> bool:
        return (
            self._run(
                "DELETE FROM push_tokens WHERE user_id = ? AND token = ?",
                (user_id, token),
            )
            > 0
        )

    def list_push_tokens(self, user_id: str) -> list:
        return self._all(
            "SELECT token, platform, device_id, created_at FROM push_tokens "
            "WHERE user_id = ? ORDER BY created_at",
            (user_id,),
        )

    # ---- telegram subscribers ----
    def upsert_telegram_subscriber(
        self, telegram_id: str, user_id: str, lang: str = "ko"
    ) -> None:
        """검증된 telegram_id 를 사용자 계정에 연결 (재등록 시 소유자·lang 갱신)."""
        self._run(
            "INSERT INTO telegram_subscribers "
            "(telegram_id, user_id, created_at, language_code) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(telegram_id) DO UPDATE SET "
            "user_id = excluded.user_id, "
            "language_code = excluded.language_code",
            (telegram_id, user_id, _now_iso(), lang),
        )

    def delete_telegram_subscriber(self, telegram_id: str) -> bool:
        return (
            self._run(
                "DELETE FROM telegram_subscribers WHERE telegram_id = ?",
                (telegram_id,),
            )
            > 0
        )

    def list_telegram_subscribers(self) -> list:
        """[{telegram_id, user_id, language_code}] — 프로필이 있는 구독자만 푸시 대상.

        language_code 는 NULL 가능 (Phase 4-B 이전 등록 row). 이 경우
        호출자가 전역 lang 폴백을 적용한다.
        """
        return self._all(
            "SELECT telegram_id, user_id, language_code "
            "FROM telegram_subscribers ORDER BY created_at"
        )


class Repository(_BaseRepository):
    """SQLite 백엔드 (개발/테스트). 기존 클래스명 유지."""

    _integrity_errors = (sqlite3.IntegrityError,)

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or _resolve_db_path()
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            for stmt in _SCHEMA_STATEMENTS:
                self._conn.execute(stmt)
            # migration (Phase 4-B): existing DBs need ADD COLUMN
            cols = {
                r[1]
                for r in self._conn.execute(
                    "PRAGMA table_info(telegram_subscribers)"
                ).fetchall()
            }
            if "language_code" not in cols:
                self._conn.execute(
                    "ALTER TABLE telegram_subscribers "
                    "ADD COLUMN language_code TEXT"
                )

            # migration (birth_time_mode): 예전엔 컬럼 자체가 없어 "시간 모름" 이 저장되지
            # 못했다(시각만 남고 모드는 항상 NULL). 기존 행은 NULL = 미지정으로 본다.
            p_cols = {r[1] for r in self._conn.execute("PRAGMA table_info(profiles)").fetchall()}
            if "birth_time_mode" not in p_cols:
                self._conn.execute("ALTER TABLE profiles ADD COLUMN birth_time_mode TEXT")


            # migration (생년월일 변경 횟수 제한)
            p_cols = {r[1] for r in self._conn.execute("PRAGMA table_info(profiles)").fetchall()}
            if "dob_change_count" not in p_cols:
                self._conn.execute(
                    "ALTER TABLE profiles ADD COLUMN dob_change_count INTEGER NOT NULL DEFAULT 0"
                )
            if "last_dob_change_at" not in p_cols:
                self._conn.execute("ALTER TABLE profiles ADD COLUMN last_dob_change_at TEXT")

            # migration (사주×MBTI 대조): 자기신고 MBTI (nullable, 없으면 건너뜀)
            if "mbti" not in p_cols:
                self._conn.execute("ALTER TABLE profiles ADD COLUMN mbti TEXT")

            # migration (2026-11 Stripe)
            u_cols = {r[1] for r in self._conn.execute("PRAGMA table_info(users)").fetchall()}
            for col in ["stripe_customer_id", "stripe_subscription_id", "subscription_status", "current_period_end", "email"]:
                if col not in u_cols:
                    self._conn.execute(f"ALTER TABLE users ADD COLUMN {col} TEXT")
            try:
                self._conn.execute("ALTER TABLE users ADD COLUMN onetime_credits INTEGER DEFAULT 0")
            except sqlite3.OperationalError:
                pass  # 이미 컬럼이 존재하면 무시
            try:
                self._conn.execute("ALTER TABLE users ADD COLUMN onetime_credits INTEGER DEFAULT 0")
            except sqlite3.OperationalError:
                pass  # 이미 컬럼이 존재하면 무시
            self._conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_stripe_customer ON users(stripe_customer_id) WHERE stripe_customer_id IS NOT NULL")
            self._conn.execute("CREATE TABLE IF NOT EXISTS stripe_events (id TEXT PRIMARY KEY, type TEXT NOT NULL, processed_at TEXT NOT NULL)")
    def _one(self, sql, params=()):
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def _all(self, sql, params=()):
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def _run(self, sql, params=()):
        with self._lock, self._conn:
            cur = self._conn.execute(sql, params)
            return cur.rowcount

    def close(self) -> None:
        self._conn.close()


class PostgresRepository(_BaseRepository):
    """PostgreSQL 백엔드 (psycopg 3 + psycopg_pool). Cloud SQL 권장."""

    def __init__(self, database_url: str):
        try:
            import psycopg
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool
        except ImportError as e:  # pragma: no cover
            raise RuntimeError(
                "SAJU_DATABASE_URL 사용에는 'psycopg[binary]' 와 'psycopg_pool' 이 필요합니다."
            ) from e
        self._integrity_errors = (psycopg.IntegrityError,)
        self._pool = ConnectionPool(
            conninfo=database_url,
            min_size=int(os.environ.get("SAJU_DB_POOL_MIN", "1")),
            max_size=int(os.environ.get("SAJU_DB_POOL_MAX", "5")),
            # prepare_threshold=None: Supabase pgbouncer(transaction 모드)에서도 안전
            kwargs={"row_factory": dict_row, "prepare_threshold": None},
            check=ConnectionPool.check_connection,  # 끊어진 연결 자동 폐기
            max_idle=60,
            open=True,
            timeout=10,
        )
        self._init_schema()

    @staticmethod
    def _q(sql: str) -> str:
        # 이 모듈의 SQL 에는 리터럴 '?' / '%' 가 없다.
        return sql.replace("?", "%s")

    # 기동/첫 요청 1회 실행되는 마이그레이션 목록.
    # (table, column, ALTER TABLE ... ADD COLUMN ...) — 대상 테이블의 컬럼을 **1회만** 조회하고
    # 없는 것만 ALTER 한다. 예전에는 컬럼마다 information_schema SELECT 를 따로 보내
    # (게다가 onetime_credits 는 같은 확인이 중복) 첫 요청마다 18회 왕복이 발생했다.
    _PG_MIGRATION_COLUMNS = (
        ("telegram_subscribers", "language_code",
         "ALTER TABLE telegram_subscribers ADD COLUMN language_code TEXT"),
        # migration (생년월일 변경 횟수 제한)
        ("profiles", "dob_change_count",
         "ALTER TABLE profiles ADD COLUMN dob_change_count INTEGER NOT NULL DEFAULT 0"),
        ("profiles", "last_dob_change_at",
         "ALTER TABLE profiles ADD COLUMN last_dob_change_at TEXT"),
        # migration (birth_time_mode): profiles 에 컬럼이 없던 시절 데이터 호환.
        # ⚠️ SQLite 블록(PRAGMA 기반)과 **반드시 쌍으로** 유지해야 한다.
        #    (이 블록이 빠져 Neon/Postgres 에서 upsert 가 UndefinedColumn 으로 실패했다)
        ("profiles", "birth_time_mode",
         "ALTER TABLE profiles ADD COLUMN birth_time_mode TEXT"),
        # migration (사주×MBTI 대조): 자기신고 MBTI (nullable, 미입력 = 건너뜀)
        ("profiles", "mbti",
         "ALTER TABLE profiles ADD COLUMN mbti TEXT"),
        # migration (2026-11 Stripe)
        ("users", "stripe_customer_id", "ALTER TABLE users ADD COLUMN stripe_customer_id TEXT"),
        ("users", "stripe_subscription_id", "ALTER TABLE users ADD COLUMN stripe_subscription_id TEXT"),
        ("users", "subscription_status", "ALTER TABLE users ADD COLUMN subscription_status TEXT"),
        ("users", "current_period_end", "ALTER TABLE users ADD COLUMN current_period_end TEXT"),
        ("users", "email", "ALTER TABLE users ADD COLUMN email TEXT"),
        ("users", "onetime_credits", "ALTER TABLE users ADD COLUMN onetime_credits INTEGER DEFAULT 0"),
    )

    # ---- 스키마 버전 체크 (콜드 스타트 최적화) ----
    # 기동 1회 비용을 "DDL 전체 실행" → "테이블 생성 보장 1문장 + 해시 조회 1문장" 으로 줄인다.
    # 해시는 아래 DDL 목록(_schema_fingerprint)에서 계산되므로, 목록을 바꾸면 자동으로 무효화된다.
    _SCHEMA_META_TABLE = "saju_schema_meta"
    _SCHEMA_META_KEY = "schema_hash"
    _SCHEMA_META_DDL = (
        "CREATE TABLE IF NOT EXISTS saju_schema_meta ("
        "  key TEXT PRIMARY KEY,"
        "  value TEXT NOT NULL,"
        "  updated_at TEXT NOT NULL"
        ")"
    )

    @classmethod
    def _schema_fingerprint(cls) -> str:
        """현재 코드가 기대하는 스키마의 SHA-256 (DDL 목록 기반)."""
        parts = list(_SCHEMA_STATEMENTS)
        parts += [ddl for _t, _c, ddl in cls._PG_MIGRATION_COLUMNS]
        parts += [
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_stripe_customer "
            "ON users(stripe_customer_id) WHERE stripe_customer_id IS NOT NULL",
            "CREATE TABLE IF NOT EXISTS stripe_events "
            "(id TEXT PRIMARY KEY, type TEXT NOT NULL, processed_at TEXT NOT NULL)",
        ]
        # 공백 차이로 해시가 흔들리지 않게 정규화한다.
        normalized = "\n".join(" ".join(p.split()) for p in parts)
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    def _apply_full_schema(self, conn) -> None:
        """전체 DDL 실행 (advisory lock 보유 상태에서 호출)."""
        for stmt in _SCHEMA_STATEMENTS:
            conn.execute(stmt)

        # ---- 마이그레이션: 필요한 컬럼 존재 여부를 1회 조회로 판정 ----
        # (예전엔 컬럼 1개당 SELECT 1회 = 18회 왕복)
        wanted = self._PG_MIGRATION_COLUMNS
        tables = sorted({t for t, _c, _d in wanted})
        rows = conn.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = ANY(%s)",
            (tables,),
        ).fetchall()
        present = {(r["table_name"], r["column_name"]) for r in rows}
        for table, column, ddl in wanted:
            if (table, column) not in present:
                conn.execute(ddl)

        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_stripe_customer ON users(stripe_customer_id) WHERE stripe_customer_id IS NOT NULL")
        conn.execute("CREATE TABLE IF NOT EXISTS stripe_events (id TEXT PRIMARY KEY, type TEXT NOT NULL, processed_at TEXT NOT NULL)")

    def _init_schema(self) -> None:
        expected = self._schema_fingerprint()
        with self._pool.connection() as conn:
            # 1) 메타 테이블 존재 보장 (1문장)
            conn.execute(self._SCHEMA_META_DDL)
            # 2) 해시 조회 (1문장)
            row = conn.execute(
                f"SELECT value FROM {self._SCHEMA_META_TABLE} WHERE key = %s",
                (self._SCHEMA_META_KEY,),
            ).fetchone()
            current = row["value"] if row else None

            # 해시가 일치하면 나머지 DDL/메타 조회를 모두 건너뛴다 (총 2문장).
            if current == expected:
                return

            # 다중 인스턴스 동시 기동 시 DDL 경쟁 방지.
            conn.execute("SELECT pg_advisory_xact_lock(7340301)")

            # 락을 기다리는 사이 다른 인스턴스가 먼저 완료했을 수 있으므로 다시 확인한다.
            row = conn.execute(
                f"SELECT value FROM {self._SCHEMA_META_TABLE} WHERE key = %s",
                (self._SCHEMA_META_KEY,),
            ).fetchone()
            if row and row["value"] == expected:
                return

            self._apply_full_schema(conn)
            conn.execute(
                f"INSERT INTO {self._SCHEMA_META_TABLE} (key, value, updated_at) "
                f"VALUES (%s, %s, %s) "
                f"ON CONFLICT (key) DO UPDATE SET "
                f"value = excluded.value, updated_at = excluded.updated_at",
                (self._SCHEMA_META_KEY, expected, _now_iso()),
            )
    def _one(self, sql, params=()):
        with self._pool.connection() as conn:
            return conn.execute(self._q(sql), params).fetchone()

    def _all(self, sql, params=()):
        with self._pool.connection() as conn:
            return list(conn.execute(self._q(sql), params).fetchall())

    def _run(self, sql, params=()):
        with self._pool.connection() as conn:
            return conn.execute(self._q(sql), params).rowcount

    def close(self) -> None:
        self._pool.close()


_singleton: Optional[_BaseRepository] = None
_singleton_lock = threading.Lock()


def _build_repository() -> _BaseRepository:
    url = os.environ.get("SAJU_DATABASE_URL", "").strip()
    if url:
        return PostgresRepository(url)
    from app.ops.env import is_production
    is_prod = is_production()
    if is_prod and not os.environ.get("SAJU_AUTH_DB_PATH"):
        raise RuntimeError(
            "SAJU_ENV=production 인데 SAJU_DATABASE_URL 이 없고 SAJU_AUTH_DB_PATH 도 "
            "지정되지 않았습니다. 컨테이너 로컬 SQLite 는 재배포 시 모든 사용자/구독 "
            "데이터가 사라집니다. PostgreSQL(SAJU_DATABASE_URL) 또는 영속 볼륨 경로"
            "(SAJU_AUTH_DB_PATH)를 지정하세요."
        )
    return Repository()


def get_repository() -> _BaseRepository:
    global _singleton
    if _singleton is None:
        with _singleton_lock:
            if _singleton is None:
                _singleton = _build_repository()
    return _singleton


def reset_repository() -> None:
    """테스트 격리용. 다음 get_repository() 호출 시 새로 생성."""
    global _singleton
    if _singleton is not None:
        try:
            _singleton.close()
        except Exception:
            pass
    _singleton = None