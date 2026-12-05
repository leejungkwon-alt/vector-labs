"""보안 조치 1차 — API 문서 비활성 / CORS 설정 회귀 테스트.

main.py 의 설정 함수(_docs_urls, _cors_settings)를 직접 검증하고,
환경변수를 바꾼 뒤 app.main 을 재임포트해 실제 앱 동작까지 확인한다.
"""
import importlib
import logging

import pytest

from app.ops.env import is_production


def _reload_main():
    import app.main as m
    return importlib.reload(m)


# ============================================================
# 1) 운영에서 openapi/docs/redoc 비활성
# ============================================================

def test_docs_urls_disabled_in_production(monkeypatch):
    monkeypatch.setenv("SAJU_ENV", "production")
    import app.main as m
    assert m._docs_urls() == {"openapi_url": None, "docs_url": None, "redoc_url": None}


def test_docs_urls_default_in_development(monkeypatch):
    monkeypatch.setenv("SAJU_ENV", "development")
    import app.main as m
    assert m._docs_urls() == {}


def test_docs_urls_disabled_when_env_unset(monkeypatch):
    """SAJU_ENV 미설정 = production(fail-closed) → 문서도 닫힌다."""
    monkeypatch.delenv("SAJU_ENV", raising=False)
    import app.main as m
    assert is_production() is True
    assert m._docs_urls()["openapi_url"] is None


@pytest.mark.parametrize("path", ["/openapi.json", "/docs", "/redoc"])
def test_production_app_rejects_docs_endpoints(monkeypatch, path):
    """실제 앱을 production 설정으로 다시 만들어 문서 경로가 404 인지 확인."""
    monkeypatch.setenv("SAJU_ENV", "production")
    monkeypatch.setenv("SAJU_JWT_SECRET", "x" * 40)  # 기동 가드 통과용
    monkeypatch.setenv("SAJU_AUTH_DB_PATH", ":memory:")
    from fastapi.testclient import TestClient

    m = _reload_main()
    assert m.app.openapi_url is None
    assert m.app.docs_url is None
    assert m.app.redoc_url is None
    assert TestClient(m.app).get(path).status_code == 404


def test_development_app_keeps_docs(monkeypatch):
    monkeypatch.setenv("SAJU_ENV", "development")
    from fastapi.testclient import TestClient

    m = _reload_main()
    assert m.app.openapi_url == "/openapi.json"
    assert TestClient(m.app).get("/openapi.json").status_code == 200


# ============================================================
# 2) CORS: 운영은 목록만, 개발은 정규식 유지
# ============================================================

def test_cors_production_uses_explicit_origins_only(monkeypatch):
    monkeypatch.setenv("SAJU_ENV", "production")
    monkeypatch.setenv(
        "SAJU_CORS_ORIGINS", "https://gyeol.example.com, https://admin.example.com"
    )
    import app.main as m
    origins, regex = m._cors_settings()
    assert origins == ["https://gyeol.example.com", "https://admin.example.com"]
    assert regex is None, "운영에서는 프리뷰 와일드카드 정규식을 쓰지 않는다"


def test_cors_production_ignores_origin_regex_env(monkeypatch):
    """운영에서 SAJU_CORS_ORIGIN_REGEX 를 설정해도 무시된다(우회 방지)."""
    monkeypatch.setenv("SAJU_ENV", "production")
    monkeypatch.setenv("SAJU_CORS_ORIGIN_REGEX", r"https://.*\.evil\.com")
    import app.main as m
    _origins, regex = m._cors_settings()
    assert regex is None


def test_cors_development_keeps_default_regex(monkeypatch):
    monkeypatch.setenv("SAJU_ENV", "development")
    monkeypatch.delenv("SAJU_CORS_ORIGIN_REGEX", raising=False)
    import app.main as m
    _origins, regex = m._cors_settings()
    assert regex == r"https://.*\.vercel\.app"


def test_cors_development_honors_custom_regex(monkeypatch):
    monkeypatch.setenv("SAJU_ENV", "development")
    monkeypatch.setenv("SAJU_CORS_ORIGIN_REGEX", r"https://preview\.example\.com")
    import app.main as m
    _origins, regex = m._cors_settings()
    assert regex == r"https://preview\.example\.com"


def test_cors_development_empty_regex_disables(monkeypatch):
    monkeypatch.setenv("SAJU_ENV", "development")
    monkeypatch.setenv("SAJU_CORS_ORIGIN_REGEX", "")
    import app.main as m
    _origins, regex = m._cors_settings()
    assert regex is None


@pytest.mark.parametrize("value", ["*", " , ", ""])
def test_cors_production_warns_on_wildcard_or_empty(monkeypatch, caplog, value):
    monkeypatch.setenv("SAJU_ENV", "production")
    monkeypatch.setenv("SAJU_CORS_ORIGINS", value)
    import app.main as m
    with caplog.at_level(logging.WARNING, logger="saju.security"):
        m._cors_settings()
    assert any("empty or '*'" in r.message for r in caplog.records)


def test_cors_production_no_warning_with_explicit_origins(monkeypatch, caplog):
    monkeypatch.setenv("SAJU_ENV", "production")
    monkeypatch.setenv("SAJU_CORS_ORIGINS", "https://gyeol.example.com")
    import app.main as m
    with caplog.at_level(logging.WARNING, logger="saju.security"):
        m._cors_settings()
    assert not any("empty or '*'" in r.message for r in caplog.records)


def test_production_app_disallows_unknown_origin(monkeypatch):
    """운영 앱: 허용 목록 밖 오리진(임의 vercel 앱)에 CORS 헤더가 붙지 않는다."""
    monkeypatch.setenv("SAJU_ENV", "production")
    monkeypatch.setenv("SAJU_JWT_SECRET", "x" * 40)
    monkeypatch.setenv("SAJU_AUTH_DB_PATH", ":memory:")
    monkeypatch.setenv("SAJU_CORS_ORIGINS", "https://gyeol.example.com")
    from fastapi.testclient import TestClient

    c = TestClient(_reload_main().app)

    evil = c.options(
        "/api/v1/auth/me",
        headers={
            "Origin": "https://attacker.vercel.app",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert evil.headers.get("access-control-allow-origin") is None

    ok = c.options(
        "/api/v1/auth/me",
        headers={
            "Origin": "https://gyeol.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert ok.headers.get("access-control-allow-origin") == "https://gyeol.example.com"


def test_development_app_allows_vercel_preview(monkeypatch):
    """개발은 기존 동작 유지 — *.vercel.app 프리뷰 허용."""
    monkeypatch.setenv("SAJU_ENV", "development")
    from fastapi.testclient import TestClient

    c = TestClient(_reload_main().app)
    r = c.options(
        "/api/v1/auth/me",
        headers={
            "Origin": "https://some-preview.vercel.app",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert r.headers.get("access-control-allow-origin") == "https://some-preview.vercel.app"

