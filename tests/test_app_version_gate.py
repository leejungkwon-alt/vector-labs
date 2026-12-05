"""강제 업데이트(최소 앱 버전) 백엔드 테스트.

- 버전 비교(semver, 비정상 입력)
- 기능 off(환경변수 미설정)
- 헤더 없음/웹 → 영향 없음 (fail-open)
- 미만 버전 차단(426) / 이상 버전 통과
- 예외 경로
- GET /api/v1/app-config 응답
"""
import importlib

import pytest
from fastapi.testclient import TestClient

from app.ops import app_version as av

ANDROID = {"X-App-Platform": "android"}


def _h(version: str) -> dict:
    return {**ANDROID, "X-App-Version": version}


@pytest.fixture
def env(monkeypatch):
    """최소 버전 기능 기본 off. 각 테스트가 필요에 따라 설정한다."""
    monkeypatch.delenv("SAJU_MIN_APP_VERSION_ANDROID", raising=False)
    monkeypatch.delenv("SAJU_LATEST_APP_VERSION_ANDROID", raising=False)
    monkeypatch.delenv("SAJU_ANDROID_STORE_URL", raising=False)
    yield monkeypatch


@pytest.fixture
def app_client(env):
    """환경변수 반영을 위해 app.main 을 재임포트한 TestClient."""
    monkeypatch = env
    monkeypatch.setenv("SAJU_ENV", "development")
    import app.main as m
    importlib.reload(m)
    return TestClient(m.app)


# ============================================================
# 1) 버전 비교
# ============================================================

@pytest.mark.parametrize(
    "value,expected",
    [
        ("1.0.4", (1, 0, 4)),
        ("1", (1,)),
        ("0.0.1", (0, 0, 1)),
        (" 1.2.3 ", (1, 2, 3)),
        ("10.20.30.40", (10, 20, 30, 40)),
        ("1.0.0", (1, 0, 0)),
    ],
)
def test_parse_version_ok(value, expected):
    assert av.parse_version(value) == expected


@pytest.mark.parametrize(
    "value",
    ["", "  ", "v1.0.0", "1.0.0-beta", "1..0", "1.0.", ".1", "a.b.c", "1.0.0.0.0",
     None, 1.0, [], "1,0,4", "-1", "1.0.-1"],
)
def test_parse_version_rejects_invalid(value):
    assert av.parse_version(value) is None


@pytest.mark.parametrize(
    "a,b,expected",
    [
        ("1.0.10", "1.0.9", 1),   # 숫자 컴포넌트 비교(문자열 비교와 다름)
        ("1.0.9", "1.0.10", -1),
        ("1.0.0", "1.0.0", 0),
        ("1.0", "1.0.0", 0),      # 컴포넌트 수 다르면 0 채움
        ("1.2", "1.10", -1),
        ("2.0.0", "1.99.99", 1),
        ("1.0.0", "1.0.1", -1),
    ],
)
def test_compare_versions(a, b, expected):
    assert av.compare_versions(a, b) == expected


@pytest.mark.parametrize("bad", ["", "abc", None, "1.0.x"])
def test_compare_versions_invalid_returns_none(bad):
    assert av.compare_versions(bad, "1.0.0") is None
    assert av.compare_versions("1.0.0", bad) is None


@pytest.mark.parametrize(
    "version,minimum,expected",
    [("1.0.3", "1.0.4", True), ("1.0.4", "1.0.4", False),
     ("1.0.10", "1.0.4", False), ("0.9", "1.0.0", True)],
)
def test_is_below_minimum(version, minimum, expected):
    assert av.is_below_minimum(version, minimum) is expected


def test_is_below_minimum_unparseable_returns_none():
    assert av.is_below_minimum("bad", "1.0.0") is None


def test_semver_sort_order_string_vs_numeric():
    """'1.0.10' > '1.0.9' — 문자열 비교라면 거짓이 된다."""
    assert "1.0.10" < "1.0.9"           # 문자열 비교(잘못된 방식)
    assert av.compare_versions("1.0.10", "1.0.9") == 1  # 올바른 방식


# ============================================================
# 2) 기능 off / 헤더 없음 (fail-open)
# ============================================================

def test_feature_off_when_env_unset(env):
    assert av.min_version_android() is None
    assert av.android_policy() is None
    assert av.requires_upgrade("android", "0.0.1") is None


def test_feature_off_when_env_invalid(env):
    env.setenv("SAJU_MIN_APP_VERSION_ANDROID", "not-a-version")
    assert av.min_version_android() is None


def test_no_header_not_blocked(app_client):
    """헤더 없음(웹/텔레그램) → 게이트 미적용."""
    env = None
    assert app_client.get("/api/v1/app-config").status_code == 200


def test_native_without_headers_not_blocked(app_client, env):
    env.setenv("SAJU_MIN_APP_VERSION_ANDROID", "1.0.4")
    importlib.reload(__import__("app.main", fromlist=["app"]))
    assert app_client.get("/api/v1/auth/me").status_code == 401  # 게이트 아님(인증 실패)


def test_web_requests_not_blocked(app_client, env):
    """웹(헤더 없음)은 최소 버전 설정과 무관하게 정상 진행."""
    env.setenv("SAJU_MIN_APP_VERSION_ANDROID", "99.0.0")
    importlib.reload(__import__("app.main", fromlist=["app"]))
    assert app_client.get("/api/v1/auth/me").status_code == 401


@pytest.mark.parametrize("bad_version", ["", "abc", "1.0.x", "v1"])
def test_unparseable_version_header_fails_open(app_client, env, bad_version):
    """파싱 불가 헤더는 차단하지 않는다."""
    env.setenv("SAJU_MIN_APP_VERSION_ANDROID", "99.0.0")
    importlib.reload(__import__("app.main", fromlist=["app"]))
    r = app_client.get("/api/v1/auth/me", headers=_h(bad_version))
    assert r.status_code != 426


def test_non_android_platform_not_blocked(env):
    env.setenv("SAJU_MIN_APP_VERSION_ANDROID", "99.0.0")
    assert av.requires_upgrade("ios", "1.0.0") is None
    assert av.requires_upgrade("web", "1.0.0") is None
    assert av.requires_upgrade(None, "1.0.0") is None


# ============================================================
# 3) 차단 / 통과
# ============================================================

def test_android_below_minimum_blocked(env):
    env.setenv("SAJU_MIN_APP_VERSION_ANDROID", "1.0.4")
    blocked = av.requires_upgrade("android", "1.0.3")
    assert blocked is not None
    assert blocked["min_version"] == "1.0.4"


def test_android_at_or_above_minimum_passes(env):
    env.setenv("SAJU_MIN_APP_VERSION_ANDROID", "1.0.4")
    assert av.requires_upgrade("android", "1.0.4") is None
    assert av.requires_upgrade("android", "1.0.10") is None
    assert av.requires_upgrade("android", "2.0.0") is None


def test_platform_header_case_insensitive(env):
    env.setenv("SAJU_MIN_APP_VERSION_ANDROID", "1.0.4")
    assert av.requires_upgrade("ANDROID", "1.0.3") is not None
    assert av.requires_upgrade("Android ", "1.0.3") is not None


def test_store_url_default(env):
    assert av.store_url() == av.DEFAULT_STORE_URL
    assert av.DEFAULT_STORE_URL.startswith("market://details?id=")


def test_store_url_override(env):
    env.setenv("SAJU_ANDROID_STORE_URL", "https://play.google.com/store/apps/details?id=x")
    assert av.store_url() == "https://play.google.com/store/apps/details?id=x"


def test_http_426_blocked_end_to_end(app_client, env):
    """실제 앱: 미만 버전 Android 요청은 426 + upgrade_required."""
    env.setenv("SAJU_MIN_APP_VERSION_ANDROID", "1.0.4")
    importlib.reload(__import__("app.main", fromlist=["app"]))
    r = app_client.get("/api/v1/auth/me", headers=_h("1.0.3"))
    assert r.status_code == 426
    body = r.json()
    assert body["code"] == "upgrade_required"
    assert body["min_version"] == "1.0.4"
    assert body["store_url"].startswith("market://")


def test_http_426_passes_when_version_ok(app_client, env):
    env.setenv("SAJU_MIN_APP_VERSION_ANDROID", "1.0.4")
    importlib.reload(__import__("app.main", fromlist=["app"]))
    r = app_client.get("/api/v1/auth/me", headers=_h("1.0.4"))
    assert r.status_code == 401  # 게이트 통과 → 인증 실패


# ============================================================
# 4) 예외 경로
# ============================================================

@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/healthz"),
        ("GET", "/health"),
        ("GET", "/ready"),
        ("GET", "/api/v1/app-config"),
        ("POST", "/api/v1/billing/webhook"),
        ("POST", "/api/v1/telegram/webhook"),
        ("POST", "/api/v1/telegram/push-daily"),
    ],
)
def test_exempt_paths_never_blocked(app_client, env, method, path):
    """차단 대상 버전이어도 예외 경로는 426 이 아니다."""
    env.setenv("SAJU_MIN_APP_VERSION_ANDROID", "99.0.0")
    importlib.reload(__import__("app.main", fromlist=["app"]))
    r = app_client.request(method, path, headers=_h("0.0.1"))
    assert r.status_code != 426, f"{path} 는 예외 경로여야 한다 (받은 코드 {r.status_code})"


def test_options_preflight_not_blocked(app_client, env):
    """CORS 프리플라이트는 차단하지 않는다."""
    env.setenv("SAJU_MIN_APP_VERSION_ANDROID", "99.0.0")
    importlib.reload(__import__("app.main", fromlist=["app"]))
    r = app_client.options("/api/v1/auth/me", headers=_h("0.0.1"))
    assert r.status_code != 426


def test_middleware_exempt_set_matches_spec():
    from app.ops.app_version_middleware import EXEMPT_PATHS

    assert EXEMPT_PATHS == frozenset(
        {
            "/health",
            "/ready",
            "/healthz",
            "/api/v1/app-config",
            "/api/v1/billing/webhook",
            "/api/v1/telegram/webhook",
            "/api/v1/telegram/push-daily",
        }
    )


# ============================================================
# 5) GET /api/v1/app-config
# ============================================================

def test_app_config_disabled_returns_null_android(app_client, env):
    r = app_client.get("/api/v1/app-config")
    assert r.status_code == 200
    assert r.json() == {"android": None}


def test_app_config_returns_policy(app_client, env):
    env.setenv("SAJU_MIN_APP_VERSION_ANDROID", "1.0.4")
    env.setenv("SAJU_LATEST_APP_VERSION_ANDROID", "1.0.6")
    importlib.reload(__import__("app.main", fromlist=["app"]))
    r = app_client.get("/api/v1/app-config")
    assert r.status_code == 200
    android = r.json()["android"]
    assert android["min_version"] == "1.0.4"
    assert android["latest_version"] == "1.0.6"
    assert android["store_url"].startswith("market://")


def test_app_config_latest_version_optional(app_client, env):
    env.setenv("SAJU_MIN_APP_VERSION_ANDROID", "1.0.4")
    importlib.reload(__import__("app.main", fromlist=["app"]))
    android = app_client.get("/api/v1/app-config").json()["android"]
    assert android["min_version"] == "1.0.4"
    assert android["latest_version"] is None


def test_app_config_requires_no_auth(app_client, env):
    """인증 헤더 없이 200 (공개 엔드포인트)."""
    assert app_client.get("/api/v1/app-config").status_code == 200


def test_app_config_has_no_user_data(app_client, env):
    env.setenv("SAJU_MIN_APP_VERSION_ANDROID", "1.0.4")
    importlib.reload(__import__("app.main", fromlist=["app"]))
    body = app_client.get("/api/v1/app-config").json()
    assert set(body.keys()) == {"android"}
    assert set(body["android"].keys()) == {"min_version", "latest_version", "store_url"}


