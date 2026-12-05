"""보안 조치 1차 — 프론트 카카오 시크릿 제거 / deploy.ps1 환경변수 회귀 테스트.

프론트는 TS 이므로 jest 가 담당하고, 여기서는 "저장소에 시크릿 참조가 남지 않았는지"를
정적 검사로 고정한다(재발 방지 가드).
"""
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"


def _read(p: pathlib.Path) -> str:
    return p.read_text(encoding="utf-8", errors="ignore")


# ============================================================
# 4) EXPO_PUBLIC_KAKAO_CLIENT_SECRET 참조 제거
# ============================================================

def test_auth_store_has_no_kakao_client_secret_reference():
    """authStore.ts 에서 시크릿 변수 '참조'가 사라졌는지 (주석 언급은 허용)."""
    src = _read(FRONTEND / "src" / "store" / "authStore.ts")
    # 주석 제거 후 실제 코드만 검사
    code = re.sub(r"//[^\n]*", "", src)
    assert "EXPO_PUBLIC_KAKAO_CLIENT_SECRET" not in code
    assert "client_secret" not in code
    # clientId(공개 값)는 유지된다
    assert "EXPO_PUBLIC_KAKAO_CLIENT_ID" in code


def test_no_expo_public_secret_references_anywhere():
    """EXPO_PUBLIC_* 중 비밀스러운 이름(secret/key/token/password)을 참조하지 않는다."""
    bad = re.compile(r"EXPO_PUBLIC_[A-Z0-9_]*(SECRET|PASSWORD|TOKEN|PRIVATE)", re.I)
    offenders = []
    for p in FRONTEND.rglob("*"):
        if not p.is_file() or p.suffix not in {".ts", ".tsx", ".js", ".json", ".md"}:
            continue
        if any(part in {"node_modules", ".expo", "dist"} for part in p.parts):
            continue
        text = _read(p)
        for m in bad.finditer(text):
            offenders.append(f"{p.relative_to(ROOT).as_posix()}: {m.group(0)}")
    assert offenders == [], f"EXPO_PUBLIC_ 에 시크릿 이름이 남아 있음: {offenders}"


def test_env_example_documents_secret_removal():
    src = _read(FRONTEND / ".env.example")
    assert "EXPO_PUBLIC_API_BASE_URL" in src
    assert "EXPO_PUBLIC_KAKAO_CLIENT_SECRET=" not in src, (
        "예시 파일에 시크릿 변수 할당이 남아 있으면 복사되어 노출된다"
    )
    assert "client_secret" in src  # 금지 안내 문구는 남긴다


def test_kakao_login_still_disabled():
    src = _read(FRONTEND / "src" / "components" / "SocialLoginModal.tsx")
    assert re.search(r"ENABLE_KAKAO_LOGIN\s*=\s*false", src)


# ============================================================
# 5) deploy.ps1: SAJU_TRUST_PROXY=1 추가 (다른 플래그는 그대로)
# ============================================================

def test_deploy_ps1_sets_trust_proxy():
    src = _read(ROOT / "deploy.ps1")
    assert "SAJU_TRUST_PROXY=1" in src
    # SAJU_ENV=production 과 같은 --update-env-vars 라인에 있어야 실제 반영된다
    line = next(l for l in src.splitlines() if "SAJU_TRUST_PROXY=1" in l)
    assert "--update-env-vars" in line
    assert "SAJU_ENV=production" in line


def test_deploy_ps1_other_flags_unchanged():
    src = _read(ROOT / "deploy.ps1")
    for flag in (
        "--port 8080",
        "--memory 1Gi",
        "--cpu-boost",
        "--timeout 300",
        "--allow-unauthenticated",
        "--startup-probe",
    ):
        assert flag in src, f"{flag} 누락"
    assert "--min-instances" not in src, "min-instances 는 이번 범위가 아니다"


def test_deploy_ps1_does_not_inline_secrets():
    """시크릿은 --set-secrets 로만 주입되어야 한다(값 하드코딩 금지)."""
    src = _read(ROOT / "deploy.ps1")
    assert "--set-secrets" in src
    # --set-secrets 라인의 "이름=secret-ref" 는 정상. 그 외 위치에 값이 있으면 안 된다.
    inline = [
        line for line in src.splitlines()
        if re.search(r"SAJU_(JWT_SECRET|DATABASE_URL|TELEGRAM_BOT_TOKEN)\s*=", line)
        and "--set-secrets" not in line
        and "--update-env-vars" not in line
    ]
    assert inline == [], f"시크릿이 인라인으로 들어간 라인: {inline}"
