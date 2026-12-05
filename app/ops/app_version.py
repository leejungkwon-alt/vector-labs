# app/ops/app_version.py
"""
네이티브 앱 최소 버전(강제 업데이트) 게이트.

목표: 서버 설정(환경변수)으로 지정한 최소 버전 미만의 **Android 앱**은
스토어 업데이트 전까지 API 사용을 막는다. 웹/텔레그램 미니앱은 대상이 아니다.

설계 원칙
- 최소 버전 값은 **환경변수로만** 온다(코드 하드코딩 금지).
- 미설정/빈 값이면 기능 자체가 off.
- 헤더가 없거나 파싱 불가하면 **차단하지 않는다(fail-open)**.
  (웹·미니앱은 헤더를 보내지 않으므로 영향 없음)
- 버전 비교는 숫자 컴포넌트 기반. "1.0.10" > "1.0.9".
"""
import os
import re

# 헤더 이름
HEADER_PLATFORM = "x-app-platform"
HEADER_VERSION = "x-app-version"

PLATFORM_ANDROID = "android"

DEFAULT_STORE_URL = "market://details?id=com.vectorlabs.gyeol"

_VERSION_RE = re.compile(r"^\d+(\.\d+)*$")


def parse_version(value) -> tuple[int, ...] | None:
    """'1.0.4' → (1, 0, 4). 비정상 입력은 None.

    허용: 점으로 구분된 숫자 컴포넌트(1 ~ 4개). 앞뒤 공백 허용.
    거부: 빈 값, 'v' 접두어, 문자/하이픈 포함, 너무 긴 컴포넌트, 5개 이상 컴포넌트.
    """
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not s or len(s) > 32:
        return None
    if not _VERSION_RE.match(s):
        return None
    parts = s.split(".")
    if len(parts) > 4:
        return None
    try:
        return tuple(int(p) for p in parts)
    except ValueError:  # pragma: no cover - 정규식상 도달 불가
        return None


def compare_versions(a, b) -> int | None:
    """(a > b) - (a < b). 둘 중 하나라도 파싱 불가면 None.

    컴포넌트 수가 다르면 0으로 채워 비교한다 (1.0 == 1.0.0).
    """
    va, vb = parse_version(a), parse_version(b)
    if va is None or vb is None:
        return None
    width = max(len(va), len(vb))
    va = va + (0,) * (width - len(va))
    vb = vb + (0,) * (width - len(vb))
    if va > vb:
        return 1
    if va < vb:
        return -1
    return 0


def is_below_minimum(version, minimum) -> bool | None:
    """version < minimum 이면 True. 비교 불가면 None(호출측이 fail-open 판단)."""
    result = compare_versions(version, minimum)
    if result is None:
        return None
    return result < 0


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def min_version_android() -> str | None:
    """유효한 최소 버전 문자열. 미설정/빈 값/파싱 불가 → None(기능 off)."""
    raw = _env("SAJU_MIN_APP_VERSION_ANDROID")
    if not raw:
        return None
    return raw if parse_version(raw) is not None else None


def latest_version_android() -> str | None:
    raw = _env("SAJU_LATEST_APP_VERSION_ANDROID")
    if not raw:
        return None
    return raw if parse_version(raw) is not None else None


def store_url() -> str:
    return _env("SAJU_ANDROID_STORE_URL") or DEFAULT_STORE_URL


def android_policy() -> dict | None:
    """공개 /app-config 응답용. 기능 off 면 None."""
    minimum = min_version_android()
    if minimum is None:
        return None
    return {
        "min_version": minimum,
        "latest_version": latest_version_android(),
        "store_url": store_url(),
    }


def requires_upgrade(platform: str | None, version: str | None) -> dict | None:
    """차단이 필요한지 판정.

    차단해야 하면 {"min_version", "latest_version", "store_url", "version"} 반환.
    차단 불필요/판정 불가(fail-open)면 None.
    """
    if not isinstance(platform, str) or platform.strip().lower() != PLATFORM_ANDROID:
        return None  # 웹/미니앱 등 → 대상 아님
    policy = android_policy()
    if policy is None:
        return None  # 기능 off
    below = is_below_minimum(version, policy["min_version"])
    if below is not True:
        return None  # 통과 / 파싱 불가(fail-open)
    return {**policy, "version": version}
