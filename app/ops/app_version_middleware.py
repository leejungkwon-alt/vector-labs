# app/ops/app_version_middleware.py
"""
최소 앱 버전 게이트 미들웨어.

`X-App-Platform: android` + `X-App-Version` 이 최소 버전 미만이면
HTTP 426 + {"code": "upgrade_required", ...} 로 응답한다.

예외 경로(차단하지 않음):
  /health, /ready, /healthz, /api/v1/app-config,
  /api/v1/billing/webhook, /api/v1/telegram/webhook, /api/v1/telegram/push-daily

헤더가 없거나 파싱 불가 → 통과(fail-open).
"""
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.ops.app_version import (
    HEADER_PLATFORM,
    HEADER_VERSION,
    requires_upgrade,
)

EXEMPT_PATHS = frozenset(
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


class AppVersionMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        path = request.url.path
        if path in EXEMPT_PATHS or request.method == "OPTIONS":
            return await call_next(request)

        blocked = requires_upgrade(
            request.headers.get(HEADER_PLATFORM),
            request.headers.get(HEADER_VERSION),
        )
        if blocked is None:
            return await call_next(request)

        return JSONResponse(
            status_code=426,
            content={
                "code": "upgrade_required",
                "min_version": blocked["min_version"],
                "latest_version": blocked["latest_version"],
                "store_url": blocked["store_url"],
                "version": blocked["version"],
            },
        )
