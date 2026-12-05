"""
소셜 identity provider 토큰 검증.

인터페이스:
    verify_provider_token(provider: str, token: str) -> dict
        성공: {"provider": str, "subject": str}
        실패: ProviderTokenError (API 레이어에서 400 매핑)

모드:
  - 개발/스테이징 (SAJU_ENV != production): 'mock:<subject>' 허용
  - 프로덕션: 실제 OIDC ID 토큰 검증 (Apple / Google / Kakao)

1-B(이 파일): dispatch 구조 + mock 경로 보존 + verifier 스텁 + JWKS 캐시 스캐폴드
1-C: Apple 실제 검증 (_verify_apple)
1-D: Google 실제 검증 (_verify_google)
1-E: Kakao 토큰 조회 API (_verify_kakao)
"""

import os
import time

import httpx
import jwt

SUPPORTED_PROVIDERS = ("apple", "google", "kakao")
MOCK_PREFIX = "mock:"
_MAX_SUBJECT_LEN = 256

_JWKS_CACHE: dict = {}
_JWKS_TTL_SECONDS = 3600
_HTTP_TIMEOUT_SECONDS = 5.0

_JWKS_URLS = {
    "apple": "https://appleid.apple.com/auth/keys",
    "google": "https://www.googleapis.com/oauth2/v3/certs",
}

_ISSUERS = {
    "apple": "https://appleid.apple.com",
    "google": "https://accounts.google.com",
}

_AUDIENCE_ENV = {
    "apple": "SAJU_APPLE_CLIENT_ID",
    "google": "SAJU_GOOGLE_CLIENT_ID",
}


class ProviderTokenError(ValueError):
    """provider 또는 토큰이 유효하지 않음."""


def _is_production() -> bool:
    from app.ops.env import is_production
    return is_production()


def _env(name: str):
    v = os.environ.get(name)
    if v is None:
        return None
    v = v.strip()
    return v or None


def _verify_mock(provider: str, token: str) -> dict:
    if _is_production():
        raise ProviderTokenError(
            "Mock provider tokens are not allowed in production. "
            "Real OIDC verification must be implemented before deploying."
        )
    subject = token[len(MOCK_PREFIX):].strip()
    if not subject:
        raise ProviderTokenError("Empty subject after 'mock:'.")
    if len(subject) > _MAX_SUBJECT_LEN:
        raise ProviderTokenError("Subject too long.")
    return {"provider": provider, "subject": subject, "email": None}


def _fetch_jwks(provider: str) -> dict:
    now = time.time()
    cached = _JWKS_CACHE.get(provider)
    if cached and now - cached[0] < _JWKS_TTL_SECONDS:
        return cached[1]
    url = _JWKS_URLS[provider]
    try:
        resp = httpx.get(url, timeout=_HTTP_TIMEOUT_SECONDS)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:
        raise ProviderTokenError(
            f"Failed to fetch JWKS for {provider}: {exc}"
        ) from exc
    keys = {}
    for jwk in payload.get("keys", []):
        kid = jwk.get("kid")
        if not kid:
            continue
        try:
            keys[kid] = jwt.algorithms.RSAAlgorithm.from_jwk(jwk)
        except Exception:
            continue
    if not keys:
        raise ProviderTokenError(f"Empty or invalid JWKS for {provider}.")
    _JWKS_CACHE[provider] = (now, keys)
    return keys


def _decode_oidc_token(provider: str, token: str, *, verify_aud: bool = True) -> dict:
    """ID 토큰 서명/issuer/audience/exp 검증 후 claims 반환."""
    # 1. 헤더 파싱 먼저 — malformed 토큰은 네트워크 없이 fail-fast
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise ProviderTokenError(f"Malformed {provider} token: {exc}") from exc

    # 2. audience(env) 확인 — 미설정이면 fail-closed
    aud_env = _AUDIENCE_ENV.get(provider)
    audience = _env(aud_env) if aud_env else None
    if verify_aud and not audience:
        raise ProviderTokenError(
            f"{aud_env} is not configured on the server; "
            f"cannot verify {provider} ID tokens."
        )

    # 3. JWKS fetch + kid lookup (kid 로테이션 시 캐시 1회 무효화 후 재시도)
    keys = _fetch_jwks(provider)
    kid = header.get("kid")
    if not kid or kid not in keys:
        _JWKS_CACHE.pop(provider, None)
        keys = _fetch_jwks(provider)
        if not kid or kid not in keys:
            raise ProviderTokenError(f"Unknown signing key id for {provider} token.")

    # 4. 서명 + 표준 클레임 검증
    options = {"require": ["exp", "iat", "iss", "aud", "sub"]}
    if not verify_aud:
        options["verify_aud"] = False

    try:
        claims = jwt.decode(
            token, key=keys[kid], algorithms=["RS256"],
            audience=audience if verify_aud else None,
            issuer=_ISSUERS[provider], options=options,
        )
    except jwt.PyJWTError as exc:
        raise ProviderTokenError(f"Invalid {provider} ID token: {exc}") from exc

    if not claims.get("sub"):
        raise ProviderTokenError(f"{provider} token missing 'sub'.")
    return claims



def _extract_email(claims: dict) -> str | None:
    """ID 토큰 claims 에서 저장 가능한 email 만 뽑는다.

    - email 클레임이 없으면 None (Apple 은 최초 동의 시에만 내려준다)
    - `email_verified` 가 명시적으로 False 면 None
      (문자열 "false" 도 False 로 본다 — 일부 provider 가 문자열로 내려준다)
    - 공백/빈 문자열/최대 길이 초과는 None
    """
    raw = claims.get("email")
    if not isinstance(raw, str):
        return None
    email = raw.strip()
    if not email or len(email) > 256:
        return None
    verified = claims.get("email_verified")
    if isinstance(verified, str):
        if verified.strip().lower() == "false":
            return None
    elif verified is False:
        return None
    return email



def _verify_apple(token: str) -> dict:
    claims = _decode_oidc_token("apple", token)
    return {
        "provider": "apple",
        "subject": claims["sub"],
        "email": _extract_email(claims),
    }



def _verify_google(token: str) -> dict:
    claims = _decode_oidc_token("google", token)
    # Google ID 토큰은 email / email_verified 를 담고 있다.
    # 이전에는 sub 만 반환해 users.email 이 항상 NULL 로 남았다(2026-12 조사).
    return {
        "provider": "google",
        "subject": claims["sub"],
        "email": _extract_email(claims),
    }



def _verify_kakao(token: str) -> dict:
    # 정책적 fail-closed: 카카오 콘솔/서버 env 미설정이면 어떤 토큰도 수용 안 함.
    # (실제 /v2/user/me 호출에는 app key가 필요 없지만,
    #  운영 환경 셋업 의무를 강제하기 위해 요구.)
    if not _env("SAJU_KAKAO_APP_KEY"):
        raise ProviderTokenError(
            "SAJU_KAKAO_APP_KEY is not configured on the server; "
            "cannot verify Kakao tokens."
        )

    # Kakao /v2/user/me: 사용자 access token으로 프로필 조회.
    # Kakao user id는 앱별 스코프이므로 그대로 subject로 사용.
    try:
        resp = httpx.get(
            "https://kapi.kakao.com/v2/user/me",
            headers={"Authorization": f"Bearer {token}"},
            timeout=_HTTP_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as exc:
        raise ProviderTokenError(
            f"Kakao API request failed: {exc}"
        ) from exc

    if resp.status_code in (401, 403):
        raise ProviderTokenError("Invalid Kakao access token.")
    if resp.status_code != 200:
        raise ProviderTokenError(
            f"Kakao API returned status {resp.status_code}."
        )

    try:
        payload = resp.json()
    except ValueError as exc:
        raise ProviderTokenError(
            "Kakao API returned non-JSON response."
        ) from exc

    kid = payload.get("id") if isinstance(payload, dict) else None
    if kid is None:
        raise ProviderTokenError("Kakao API response missing 'id'.")

    subject = str(kid).strip()
    if not subject:
        raise ProviderTokenError("Kakao returned empty user id.")
    if len(subject) > _MAX_SUBJECT_LEN:
        raise ProviderTokenError("Kakao user id too long.")

    return {"provider": "kakao", "subject": subject, "email": None}





_VERIFIERS: dict = {
    "apple": _verify_apple,
    "google": _verify_google,
    "kakao": _verify_kakao,
}


def verify_provider_token(provider: str, token: str) -> dict:
    if not isinstance(provider, str):
        raise ProviderTokenError("provider must be a string")
    p = provider.lower().strip()
    # _APPLE_PROD_GUARD: 프로덕션에서 apple 로그인 차단 (개발자 계정 확보 전)
    import os as _os_apple_guard
    if p == "apple" and _os_apple_guard.getenv("SAJU_ENV", "development").lower() == "production":
        raise ProviderTokenError("Apple login is temporarily not allowed in production")
    if p not in SUPPORTED_PROVIDERS:
        raise ProviderTokenError(
            f"Unsupported provider: {provider!r}. "
            f"Supported: {SUPPORTED_PROVIDERS}"
        )
    if not isinstance(token, str) or not token:
        raise ProviderTokenError(
            "provider_token must be a non-empty string. "
            "Use 'mock:<subject>' in dev or a real OIDC ID token."
        )
    if token.startswith(MOCK_PREFIX):
        return _verify_mock(p, token)
    return _VERIFIERS[p](token)
