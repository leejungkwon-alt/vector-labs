import os

# [테스트 전용 설정] 테스트 환경임을 명시

# [테스트 전용 설정]
# pytest 실행 시 수백 개의 요청을 아주 빠르게 보내므로, 
# 기본 Rate Limit(120회/분)에 걸려 429 에러가 나는 것을 방지합니다.
# 테스트는 항상 개발 모드로 고정 (SAJU_ENV 미설정은 이제 production 으로 취급됨)
os.environ["SAJU_ENV"] = "development"
os.environ["SAJU_RATE_LIMIT_MAX"] = "10000"
os.environ["SAJU_RATE_LIMIT_WINDOW"] = "60"
# 인증 발급 전용 한도도 테스트에서는 사실상 비활성화한다.
# (기본값 20/분은 스위트 전체의 /auth/anonymous 호출을 누적시켜 429 를 만든다.
#  전용 한도 자체는 tests/test_rate_limit_auth_paths.py 가 앱을 따로 만들어 검증한다.)
os.environ["SAJU_RATE_LIMIT_AUTH_MAX"] = "10000"
os.environ["SAJU_RATE_LIMIT_AUTH_WINDOW"] = "60"

# 테스트는 항상 SQLite 로 격리. PostgreSQL 백엔드 테스트는 SAJU_TEST_DATABASE_URL 로 명시 실행.
os.environ.pop("SAJU_DATABASE_URL", None)
