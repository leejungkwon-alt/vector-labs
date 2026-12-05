# app/main.py
"""
FastAPI 진입점 — 운영 계층 포함.
"""
import os
import logging

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.endpoints import saju, report, compatibility, daily, telegram
from app.auth.router import router as auth_router
from app.ops.app_version_middleware import AppVersionMiddleware
from app.ops.logging_config import configure_logging
from app.ops.middleware import RequestContextMiddleware
from app.ops.env import is_production, validate_startup
from app.ops.rate_limit import RateLimitMiddleware

configure_logging()


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """앱 부팅 시 프로덕션 필수 환경변수 검증 (fail-closed)."""
    validate_startup()
    yield


def _docs_urls() -> dict:
    """운영에서는 API 스키마/문서를 닫는다 (정찰 표면 제거).

    - production: /openapi.json, /docs, /redoc 비활성 (None)
    - 그 외: FastAPI 기본값 유지
    """
    if is_production():
        return {"openapi_url": None, "docs_url": None, "redoc_url": None}
    return {}


def _cors_settings() -> tuple[list[str], str | None]:
    """(allow_origins, allow_origin_regex) 를 계산한다.

    운영: SAJU_CORS_ORIGINS 목록만 허용. 정규식(프리뷰 와일드카드)은 쓰지 않는다.
          목록이 비었거나 '*' 이면 기동 시 경고한다.
    개발: 기존 동작 유지 (기본 '*', 정규식 기본값 = *.vercel.app).
    """
    origins = [
        o.strip()
        for o in os.getenv("SAJU_CORS_ORIGINS", "*").split(",")
        if o.strip()
    ]
    if is_production():
        if not origins or "*" in origins:
            logging.getLogger("saju.security").warning(
                "SAJU_CORS_ORIGINS is empty or '*' in production. "
                "Set explicit origins (e.g. https://your-app.vercel.app)."
            )
        return origins, None
    return origins, (os.getenv("SAJU_CORS_ORIGIN_REGEX", r"https://.*\.vercel\.app").strip() or None)


def _rate_limit_settings() -> dict:
    """레이트리밋 설정 (전역 + 인증 발급 엔드포인트 전용 한도)."""
    return {
        "max_requests": int(os.getenv("SAJU_RATE_LIMIT_MAX", "120")),
        "window_seconds": int(os.getenv("SAJU_RATE_LIMIT_WINDOW", "60")),
        "auth_max_requests": int(os.getenv("SAJU_RATE_LIMIT_AUTH_MAX", "20")),
        "auth_window_seconds": int(os.getenv("SAJU_RATE_LIMIT_AUTH_WINDOW", "60")),
    }


app = FastAPI(
    title="Gyeol API",
    version="1.0.0",
    description="Deterministic Four Pillars engine for Gyeol (Read the grain of your life).",
    lifespan=_lifespan,
    **_docs_urls(),
)

# Starlette: 마지막에 add 한 미들웨어가 가장 바깥(outermost).
# 요청 흐름: CORS -> RequestContext -> RateLimit -> 라우터
# (그래서 429/500 응답에도 CORS 헤더가 붙는다.)
app.add_middleware(RateLimitMiddleware, **_rate_limit_settings())

app.add_middleware(RequestContextMiddleware)

# 최소 앱 버전 게이트 (Android 전용, 헤더 없으면 통과).
# RateLimit 바깥(먼저 add 된 것이 innermost)에 두어 426 응답에도 CORS 헤더가 붙는다.
app.add_middleware(AppVersionMiddleware)

_cors_origins, _cors_regex = _cors_settings()

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=_cors_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "X-RateLimit-Limit", "X-RateLimit-Remaining"],
)

app.include_router(saju.router, prefix="/api/v1/saju", tags=["Saju"])
app.include_router(report.router, prefix="/api/v1/saju", tags=["Report"])
app.include_router(compatibility.router, prefix="/api/v1/saju", tags=["Compatibility"])
app.include_router(daily.router, prefix="/api/v1/saju", tags=["Daily"])
app.include_router(auth_router, prefix="/api/v1/auth", tags=["Auth"])
app.include_router(telegram.router, prefix="/api/v1/telegram", tags=["Telegram"])

from app.api.v1.endpoints import billing
app.include_router(billing.router, prefix="/api/v1/billing", tags=["billing"])

from app.api.v1.endpoints import app_config
app.include_router(app_config.router, prefix="/api/v1", tags=["app"])

@app.get("/")
def root():
    return {"message": "Saju Engine API is running successfully!"}


@app.get("/healthz")
def healthz():
    """Startup/liveness probe — 외부 의존성 없음 (즉시 200)."""
    return {"status": "ok"}


@app.get("/health")  # 기존 경로 유지 (클라이언트 호환)
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    """Readiness probe — DB(SELECT 1) 까지 확인. 실패 시 503.

    Cloud Run startup probe 에는 연결하지 않는다 (Neon 콜드 스타트 시
    재시작 루프 방지). deploy.ps1 스모크 테스트 + 모니터링 용.
    """
    from app.auth.repository import get_repository

    try:
        get_repository().ping()
        return {"status": "ready", "db": "ok"}
    except Exception as e:
        logging.getLogger("saju.ops").error("readiness check failed: %s", e)
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "db": "error",
                "error": type(e).__name__,
            },
        )

