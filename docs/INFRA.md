# 인프라 · DB 구성 (INFRA)

> 최종 갱신: 2026-12-04
> 이 문서는 **DB 위치와 백엔드 선택 규칙**만 정리한다. 값(연결 문자열)은 **여기에 적지 않는다**.
> 연결 문자열 원본은 **GCP Secret Manager 시크릿 `saju-database-url`** 에 있다.

> ⚠️ 이전 문서/주석에는 운영 DB를 "PostgreSQL (Cloud SQL)" 로 적어 둔 곳이 있다
> (`app/auth/repository.py:9`, `app/auth/repository.py:699`, `.env.example`).
> **실제 운영 DB는 Neon PostgreSQL** 이며, 아래 내용이 최신이다. (코드 주석은 미수정)


---

## 1. 한눈에 보기

| 환경 | DB | 비고 |
|---|---|---|
| **운영(배포)** | **Neon PostgreSQL** (서버리스 Postgres) | Cloud Run + Secret Manager 경유 주입 |
| **로컬 개발/테스트** | **SQLite 파일** | `data/auth.db` (스키마만 있고 행 0개) |

- 백엔드는 **`SAJU_DATABASE_URL` 하나로 갈린다.** 값이 있으면 PostgreSQL(Neon), 없으면 SQLite.
- 저장소에는 **연결 문자열을 커밋하지 않는다.** 운영 값은 **GCP Secret Manager** 에 둔다.

---

## 2. 백엔드 선택 규칙 (코드 근거)

`app/auth/repository.py:801-814`

```python
801: def _build_repository() -> _BaseRepository:
802:     url = os.environ.get("SAJU_DATABASE_URL", "").strip()
803:     if url:
804:         return PostgresRepository(url)          # ← Neon PostgreSQL
805:     from app.ops.env import is_production
806:     is_prod = is_production()
807:     if is_prod and not os.environ.get("SAJU_AUTH_DB_PATH"):
808:         raise RuntimeError("... PostgreSQL(SAJU_DATABASE_URL) 또는 영속 볼륨 경로 ...")
814:     return Repository()                          # ← SQLite (개발/테스트)
```

| 순위 | 조건 | 결과 |
|---|---|---|
| ① | `SAJU_DATABASE_URL` 설정됨 | **Neon PostgreSQL** (`PostgresRepository`) |
| ② | `SAJU_ENV=production` + 둘 다 미설정 | **기동 실패**(RuntimeError, fail-fast) |
| ③ | 그 외 | **SQLite** — 경로는 `SAJU_AUTH_DB_PATH` (기본 `data/auth.db`) |

추가 fail-fast: `app/ops/env.py:44-52` (production에서 `SAJU_DATABASE_URL`·`SAJU_AUTH_DB_PATH` 둘 다 없으면 기동 거부)

---

## 3. 운영: Neon PostgreSQL

### 3-1. 접속 방식
- 드라이버: **`psycopg` 3 + `psycopg_pool`** (`app/auth/repository.py:698-720`)
- `ConnectionPool(conninfo=SAJU_DATABASE_URL, min_size=SAJU_DB_POOL_MIN(기본 1), max_size=SAJU_DB_POOL_MAX(기본 5), ...)`
- `prepare_threshold=None` 사용 (`repository.py:715-716`) → **pgbouncer(transaction 모드) 호환**
  - ※ Neon은 기본적으로 **PgBouncer 풀러 엔드포인트(`-pooler`)** 를 제공하므로 이 설정이 그대로 유효하다.

### 3-2. 연결 문자열 형태 (값은 문서에 쓰지 않음)
```
postgresql://<user>:<password>@<host>[-pooler].<region>.aws.neon.tech/<dbname>?sslmode=require
```
- **Neon은 SSL 필수** → `sslmode=require` 포함.
- 서버리스/콜드스타트 환경에서는 **pooler 엔드포인트** 사용 권장(연결 수 절감).

### 3-3. 주입 경로 (배포)
`deploy.ps1:37`
```
--set-secrets="SAJU_DATABASE_URL=saju-database-url:latest,..."
```
→ Secret Manager 시크릿 **`saju-database-url`** 의 최신 버전을 `SAJU_DATABASE_URL` 로 주입.
→ **연결 문자열은 deploy.ps1에도, 저장소에도 평문으로 존재하지 않는다.**

### 3-4. 환경변수 목록 (이름만)
| 이름 | 용도 | 필수 |
|---|---|---|
| `SAJU_DATABASE_URL` | Neon PostgreSQL 연결 문자열 | 운영 필수 |
| `SAJU_DB_POOL_MIN` | 커넥션 풀 최소 (기본 1) | 선택 |
| `SAJU_DB_POOL_MAX` | 커넥션 풀 최대 (기본 5) | 선택 |
| `SAJU_AUTH_DB_PATH` | SQLite 경로 (개발용, 운영 대체 경로) | 선택 |

---

## 4. 로컬: SQLite

| 항목 | 값 |
|---|---|
| 경로 | `data/auth.db` |
| 크기 | 약 76 KB (스키마만, **모든 테이블 0행**) |
| 테이블 | `users`, `profiles`, `user_addons`, `push_tokens`, `purchases`, `telegram_subscribers`, `report_unlocks`, `stripe_events` |
| 선택 조건 | `SAJU_DATABASE_URL` 미설정 (현재 로컬 상태) |

- 현재 이 PC: `SAJU_DATABASE_URL` **미설정**, `SAJU_ENV` **미설정**(= development), `.env` 파일 **없음**(`.env.example`만 존재)
- 로컬에서 **Neon에 붙이려면** `SAJU_DATABASE_URL` 을 환경변수 또는 `.env`(gitignored)로 설정한다.

---

## 5. 스키마

- 테이블 생성/마이그레이션은 **`app/auth/repository.py`** 내부에서 수행(`CREATE TABLE`, `ALTER TABLE ... ADD COLUMN` 런타임 보정).
- 두 백엔드(SQLite/PostgreSQL)가 **같은 테이블 구조**를 공유한다.
- SQL은 `?` 플레이스홀더로 작성하고 PostgreSQL 백엔드에서 `%s` 로 변환한다(`repository.py:17-18`).

---

## 6. 운영 시 주의

| 항목 | 내용 |
|---|---|
| **SQLite 를 운영에 쓰면 안 됨** | Cloud Run 컨테이너 파일시스템은 휘발성 → 재배포마다 사용자/구독 데이터 소실 (`repository.py:12-15`) |
| **Neon 무료 플랜 유휴** | 오래 미사용 시 컴퓨트 일시정지 → 첫 요청이 느릴 수 있고, `ConnectionPool` 의 `check=check_connection` + `max_idle=60` 로 끊긴 연결은 자동 폐기됨 |
| **SSL** | Neon은 TLS 필수(`sslmode=require`). 프록시 뒤에서 `sslmode` 누락 시 연결 실패 |
| **풀 크기** | 서버리스 인스턴스가 여러 개면 총 연결 수 = 인스턴스 수 × `SAJU_DB_POOL_MAX`. Neon 연결 한도를 넘지 않게 조정 |
| **시크릿 로테이션** | Neon 비밀번호 교체 시 Secret Manager `saju-database-url` 새 버전 추가 → 재배포(`deploy.ps1`) 필요 |
| **백업** | Neon의 PITR/브랜치 기능 사용 권장. 로컬 `data/auth.db` 는 백업 대상 아님(빈 DB) |

---

## 7. 자주 쓰는 확인 명령

```powershell
# 1) 현재 어떤 DB 백엔드가 선택될지 (값은 출력하지 않고 SET/empty 만 확인)
if ($env:SAJU_DATABASE_URL) { "Neon(PostgreSQL) 모드" } else { "SQLite 모드" }

# 2) 로컬 SQLite 테이블/행 수 (읽기 전용)
python -c "import sqlite3;c=sqlite3.connect('file:data/auth.db?mode=ro',uri=True);rows=c.execute('SELECT name FROM sqlite_master WHERE type=?',('table',)).fetchall();[print(t,c.execute('SELECT COUNT(*) FROM '+t).fetchone()[0],'rows') for (t,) in rows]"

# 3) 배포 시 DB 시크릿 이름 확인 (값 아님)
Select-String -Path deploy.ps1 -Pattern 'SAJU_DATABASE_URL='
```
