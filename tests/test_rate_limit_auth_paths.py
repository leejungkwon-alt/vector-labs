"""보안 조치 1차 — 레이트리밋: 프록시 홉 수 / 인증 발급 전용 한도 회귀 테스트."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.ops.rate_limit import RateLimitMiddleware, _is_auth_issue_path, _trust_hops


def _make_app(max_requests=100, window_seconds=60, auth_max_requests=0, auth_window_seconds=60):
    app = FastAPI()
    app.add_middleware(
        RateLimitMiddleware,
        max_requests=max_requests,
        window_seconds=window_seconds,
        auth_max_requests=auth_max_requests,
        auth_window_seconds=auth_window_seconds,
    )

    @app.get("/ping")
    def ping():
        return {"ok": True}

    @app.post("/api/v1/auth/anonymous")
    def anon():
        return {"ok": True}

    @app.post("/api/v1/auth/login/{provider}")
    def login(provider: str):
        return {"ok": True}

    @app.get("/api/v1/auth/me")
    def me():
        return {"ok": True}

    return app


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("SAJU_TRUST_PROXY", raising=False)
    monkeypatch.delenv("SAJU_TRUST_PROXY_HOPS", raising=False)


# ============================================================
# 3-a) 홉 수 (SAJU_TRUST_PROXY_HOPS)
# ============================================================

def test_hops_default_is_one():
    assert _trust_hops() == 1


@pytest.mark.parametrize("value,expected", [("2", 2), ("3", 3), ("0", 1), ("-5", 1), ("abc", 1), ("", 1)])
def test_hops_parsing(monkeypatch, value, expected):
    monkeypatch.setenv("SAJU_TRUST_PROXY_HOPS", value)
    assert _trust_hops() == expected


def test_hops_1_uses_rightmost_ip(monkeypatch):
    """기본(1): 클라이언트가 왼쪽에 위조 IP 를 넣어도 **오른쪽(프록시가 붙인) 값**을 쓴다."""
    monkeypatch.setenv("SAJU_TRUST_PROXY", "1")
    client = TestClient(_make_app(max_requests=1))
    h = {"X-Forwarded-For": "9.9.9.9, 1.1.1.1"}  # 9.9.9.9 = 위조
    assert client.get("/ping", headers=h).status_code == 200
    # 같은 실제 IP(1.1.1.1) → 같은 버킷 → 429
    assert client.get("/ping", headers=h).status_code == 429


def test_hops_1_forged_leftmost_rotation_does_not_bypass(monkeypatch):
    """왼쪽 값만 바꿔가며 XFF 를 회전해도 우회되지 않는다."""
    monkeypatch.setenv("SAJU_TRUST_PROXY", "1")
    client = TestClient(_make_app(max_requests=1))
    r1 = client.get("/ping", headers={"X-Forwarded-For": "1.1.1.1, 2.2.2.2"})
    r2 = client.get("/ping", headers={"X-Forwarded-For": "8.8.8.8, 2.2.2.2"})
    assert r1.status_code == 200
    assert r2.status_code == 429


def test_hops_2_skips_one_proxy_hop(monkeypatch):
    """hops=2: CDN→LB 처럼 홉이 2개일 때 오른쪽에서 2번째를 클라이언트로 본다."""
    monkeypatch.setenv("SAJU_TRUST_PROXY", "1")
    monkeypatch.setenv("SAJU_TRUST_PROXY_HOPS", "2")
    client = TestClient(_make_app(max_requests=1))
    same = {"X-Forwarded-For": "1.1.1.1, 3.3.3.3, 10.0.0.1"}
    other = {"X-Forwarded-For": "2.2.2.2, 3.3.3.3, 10.0.0.1"}
    assert client.get("/ping", headers=same).status_code == 200
    # 왼쪽 1.1.1.1 → 2.2.2.2 로 바꿔도 2번째 값(3.3.3.3)이 같으므로 같은 버킷
    assert client.get("/ping", headers=other).status_code == 429


def test_hops_greater_than_entries_falls_back_to_first(monkeypatch):
    monkeypatch.setenv("SAJU_TRUST_PROXY", "1")
    monkeypatch.setenv("SAJU_TRUST_PROXY_HOPS", "5")
    client = TestClient(_make_app(max_requests=1))
    h = {"X-Forwarded-For": "1.1.1.1, 2.2.2.2"}
    assert client.get("/ping", headers=h).status_code == 200
    assert client.get("/ping", headers=h).status_code == 429


# ============================================================
# 3-b) 인증 발급 엔드포인트 전용 한도
# ============================================================

@pytest.mark.parametrize(
    "path,expected",
    [
        ("/api/v1/auth/anonymous", True),
        ("/api/v1/auth/anonymous/", True),
        ("/api/v1/auth/login/google", True),
        ("/api/v1/auth/login/telegram", True),
        ("/api/v1/auth/me", False),
        ("/api/v1/auth/me/profile", False),
        ("/api/v1/saju/calculate", False),
    ],
)
def test_is_auth_issue_path(path, expected):
    assert _is_auth_issue_path(path) is expected


def test_auth_path_has_lower_limit_than_global(monkeypatch):
    """전역 100 이어도 /auth/anonymous 는 3회에서 막힌다."""
    client = TestClient(_make_app(max_requests=100, auth_max_requests=3))
    codes = [client.post("/api/v1/auth/anonymous").status_code for _ in range(4)]
    assert codes[:3] == [200, 200, 200]
    assert codes[3] == 429


def test_auth_limit_response_reports_auth_limit(monkeypatch):
    client = TestClient(_make_app(max_requests=100, auth_max_requests=2))
    client.post("/api/v1/auth/anonymous")
    client.post("/api/v1/auth/anonymous")
    r = client.post("/api/v1/auth/anonymous")
    assert r.status_code == 429
    assert r.headers["X-RateLimit-Limit"] == "2"


def test_auth_limit_applies_to_login_routes(monkeypatch):
    """/auth/login/{provider} 도 전용 한도에 걸린다."""
    client = TestClient(_make_app(max_requests=100, auth_max_requests=2))
    assert client.post("/api/v1/auth/login/google").status_code == 200
    assert client.post("/api/v1/auth/login/apple").status_code == 200
    assert client.post("/api/v1/auth/login/kakao").status_code == 429


def test_auth_limit_does_not_affect_other_endpoints(monkeypatch):
    """전용 한도를 소진해도 일반 엔드포인트는 계속 허용(버킷 분리)."""
    client = TestClient(_make_app(max_requests=10, auth_max_requests=1))
    assert client.post("/api/v1/auth/anonymous").status_code == 200
    assert client.post("/api/v1/auth/anonymous").status_code == 429  # 전용 한도 소진
    assert client.get("/api/v1/auth/me").status_code == 200  # 일반 경로는 OK
    assert client.get("/ping").status_code == 200


def test_auth_limit_disabled_by_default(monkeypatch):
    """auth_max_requests 미지정(0) 이면 전용 한도 비활성 = 기존 동작 유지."""
    client = TestClient(_make_app(max_requests=5))
    codes = [client.post("/api/v1/auth/anonymous").status_code for _ in range(5)]
    assert codes == [200] * 5
    assert client.post("/api/v1/auth/anonymous").status_code == 429  # 전역 5회에서


def test_global_limit_disabled_zero_keeps_old_behavior(monkeypatch):
    """SAJU_RATE_LIMIT_MAX=0 → 전체 비활성 (기존 동작)."""
    client = TestClient(_make_app(max_requests=0, auth_max_requests=1))
    codes = [client.post("/api/v1/auth/anonymous").status_code for _ in range(5)]
    assert codes == [200] * 5

