# app/ops/rate_limit.py
"""
IP 기반 슬라이딩 윈도우 rate limit (인메모리, 단일 프로세스용).

SAJU_RATE_LIMIT_MAX=0 이면 비활성화.

프록시 환경
- SAJU_TRUST_PROXY=1 이면 X-Forwarded-For 를 신뢰한다.
- SAJU_TRUST_PROXY_HOPS=N (기본 1): 오른쪽에서 N번째 IP 를 클라이언트로 본다.
  Cloud Run 처럼 홉이 1개면 기본값 그대로 leftmost 여도 되지만, 앞단에 CDN/LB 가
  하나 더 있으면 N=2 로 늘려 **클라이언트가 위조해 넣은 왼쪽 값**을 버린다.
- 미설정 시 기존 동작 유지(request.client.host).

인증 발급 엔드포인트 전용 한도
- POST /auth/anonymous, POST /auth/login/* 는 전역 한도와 별도로 더 낮은 한도를 건다.
  (익명 계정 대량 생성/로그인 무차별 시도를 막기 위함)
"""
import os
import re
from collections import defaultdict, deque
from time import monotonic

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse


_TRUTHY = ("1", "true", "yes", "on")

# 전용 한도를 적용할 경로 (정규식). 인증서 발급/로그인 계열만.
AUTH_PATH_PATTERNS = (
    re.compile(r"^/api/v1/auth/anonymous/?$"),
    re.compile(r"^/api/v1/auth/login/[^/]+/?$"),
)
AUTH_PATH_PREFIX = "/api/v1/auth/anonymous"
AUTH_LOGIN_PREFIX = "/api/v1/auth/login/"


def _trust_proxy() -> bool:
    """SAJU_TRUST_PROXY=1/true/yes/on 일 때만 프록시 헤더 신뢰."""
    return os.environ.get("SAJU_TRUST_PROXY", "").strip().lower() in _TRUTHY


def _trust_hops() -> int:
    """X-Forwarded-For 에서 클라이언트 IP 로 볼 위치(오른쪽부터 1-based). 최소 1."""
    raw = os.environ.get("SAJU_TRUST_PROXY_HOPS", "1").strip()
    try:
        hops = int(raw)
    except ValueError:
        return 1
    return max(1, hops)


def _client_ip(request: Request) -> str:
    """클라이언트 IP 반환.

    - SAJU_TRUST_PROXY 활성 + X-Forwarded-For 존재:
      오른쪽에서 SAJU_TRUST_PROXY_HOPS 번째 IP 사용.
      (기본 1 = XFF 마지막 값. 프록시가 덧붙인 신뢰 가능한 홉)
    - 그 외: request.client.host (기존 동작 유지, 스푸핑 방지).
    """
    if _trust_proxy():
        xff = request.headers.get("x-forwarded-for", "").strip()
        if xff:
            parts = [p.strip() for p in xff.split(",") if p.strip()]
            if parts:
                idx = len(parts) - _trust_hops()
                return parts[idx] if idx >= 0 else parts[0]
    return request.client.host if request.client else "unknown"


def _is_auth_issue_path(path: str) -> bool:
    """익명 발급/소셜 로그인처럼 계정을 새로 만들 수 있는 경로인지."""
    if path.startswith(AUTH_PATH_PREFIX) or path.startswith(AUTH_LOGIN_PREFIX):
        return True
    return any(p.match(path) for p in AUTH_PATH_PATTERNS)


class _Bucket:
    """(키 → 슬라이딩 윈도우 deque) 한도 하나를 관리한다."""

    def __init__(self, max_requests: int, window_seconds: int):
        self.max_requests = max_requests
        self.window = window_seconds
        self._hits: dict[str, deque] = defaultdict(deque)

    def hit(self, key: str) -> tuple[bool, int]:
        """기록 후 (허용여부, 남은횟수) 반환. max_requests<=0 이면 항상 허용."""
        if self.max_requests <= 0:
            return True, 0
        now = monotonic()
        bucket = self._hits[key]
        cutoff = now - self.window
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            return False, 0
        bucket.append(now)
        return True, max(0, self.max_requests - len(bucket))

    def peek_remaining(self, key: str) -> int:
        if self.max_requests <= 0:
            return 0
        cutoff = monotonic() - self.window
        bucket = self._hits[key]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        return max(0, self.max_requests - len(bucket))


class RateLimitMiddleware(BaseHTTPMiddleware):
    # 헬스체크·프리플라이트는 우회
    EXEMPT_PATHS = {"/health", "/ready", "/"}

    def __init__(
        self,
        app,
        max_requests: int = 120,
        window_seconds: int = 60,
        auth_max_requests: int = 0,
        auth_window_seconds: int = 60,
    ):
        super().__init__(app)
        self.max_requests = max_requests
        self.window = window_seconds
        self._global = _Bucket(max_requests, window_seconds)
        # auth_max_requests<=0 이면 전용 한도 비활성(기존 동작과 동일)
        self._auth = (
            _Bucket(auth_max_requests, auth_window_seconds)
            if auth_max_requests > 0
            else None
        )

    def _limit_exceeded(self, limit: int, window: int) -> JSONResponse:
        return JSONResponse(
            status_code=429,
            content={"detail": "Rate limit exceeded. Slow down."},
            headers={
                "Retry-After": str(window),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )

    async def dispatch(self, request: Request, call_next):
        if self.max_requests <= 0:
            return await call_next(request)

        path = request.url.path
        if path in self.EXEMPT_PATHS or request.method == "OPTIONS":
            return await call_next(request)

        ip = _client_ip(request)

        # 1) 인증 발급 엔드포인트는 먼저 더 낮은 전용 한도를 검사한다.
        if self._auth is not None and _is_auth_issue_path(path):
            allowed, _remaining = self._auth.hit(ip)
            if not allowed:
                return self._limit_exceeded(
                    self._auth.max_requests, self._auth.window
                )

        # 2) 전역 한도
        allowed, remaining = self._global.hit(ip)
        if not allowed:
            return self._limit_exceeded(self.max_requests, self.window)

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(self.max_requests)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        return response
