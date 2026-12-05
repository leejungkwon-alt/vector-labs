"""Google Play 구매 계정 바인딩(obfuscatedAccountId) 서버 검증 테스트.

- 기본(off): 바인딩 값이 없어도 경고만 남기고 지급한다 (구버전 앱 호환)
- SAJU_REQUIRE_PLAY_BINDING=1 (on): 바인딩 값이 없으면 403 으로 거부한다
- 값이 있는 경우: 본인 uuid → 통과, 타 계정 uuid → 403 (모드 무관)
"""
import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

SUBS = "gyeol_premium_monthly"
ONETIME = "gyeol_onetime_credit"
VERIFY = "/api/v1/billing/google/verify"


@pytest.fixture
def fresh_auth(tmp_path, monkeypatch):
    monkeypatch.setenv("SAJU_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    from app.auth.repository import reset_repository
    reset_repository()
    yield monkeypatch
    reset_repository()


@pytest.fixture
def binding_off(fresh_auth):
    """기본값: 스위치 미설정."""
    fresh_auth.delenv("SAJU_REQUIRE_PLAY_BINDING", raising=False)
    return fresh_auth


@pytest.fixture
def binding_on(fresh_auth):
    fresh_auth.setenv("SAJU_REQUIRE_PLAY_BINDING", "1")
    return fresh_auth


def _linked_user():
    """익명 발급 후 소셜 연동(=is_anonymous False)으로 결제 가능 상태를 만든다."""
    r = client.post("/api/v1/auth/anonymous")
    assert r.status_code == 200, r.text
    body = r.json()
    linked = client.post(
        "/api/v1/auth/link/apple",
        headers={"Authorization": f"Bearer {body['access_token']}"},
        json={"provider_token": f"mock:sub-{body['user']['id']}"},
    )
    assert linked.status_code == 200, linked.text
    return linked.json()


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _mock_subscription(monkeypatch, obfuscated=None):
    from app.services import google_play

    async def fake_get_subscription(token):
        data = {
            "subscriptionState": "SUBSCRIPTION_STATE_ACTIVE",
            "lineItems": [{"productId": SUBS, "expiryTime": "2099-01-01T00:00:00Z"}],
        }
        if obfuscated is not None:
            data["externalAccountIdentifiers"] = {"obfuscatedExternalAccountId": obfuscated}
        return data

    monkeypatch.setattr(google_play, "get_subscription", fake_get_subscription)


def _mock_onetime(monkeypatch, obfuscated=None):
    from app.services import google_play

    async def fake_get_product_purchase(sku, token):
        data = {"purchaseState": 0, "orderId": "GPA.1234-5678"}
        if obfuscated is not None:
            data["obfuscatedExternalAccountId"] = obfuscated
        return data

    monkeypatch.setattr(google_play, "get_product_purchase", fake_get_product_purchase)


# ============================================================
# 1) 기본 모드(off): 바인딩 없음 → 경고 후 통과
# ============================================================

def test_offset_subscription_without_binding_passes(binding_off, monkeypatch, caplog):
    _mock_subscription(monkeypatch, obfuscated=None)
    u = _linked_user()
    with caplog.at_level("WARNING", logger="saju.billing"):
        r = client.post(
            VERIFY,
            headers=_h(u["access_token"]),
            json={"sku": SUBS, "purchaseToken": "tok-sub-off"},
        )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ok"
    assert any("no obfuscated account id" in rec.message for rec in caplog.records)


def test_offset_onetime_without_binding_passes(binding_off, monkeypatch):
    _mock_onetime(monkeypatch, obfuscated=None)
    u = _linked_user()
    r = client.post(
        VERIFY,
        headers=_h(u["access_token"]),
        json={"sku": ONETIME, "purchaseToken": "tok-one-off"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ok"


# ============================================================
# 2) 엄격 모드(on): 바인딩 없음 → 403
# ============================================================

def test_strict_subscription_without_binding_rejected(binding_on, monkeypatch):
    _mock_subscription(monkeypatch, obfuscated=None)
    u = _linked_user()
    r = client.post(
        VERIFY,
        headers=_h(u["access_token"]),
        json={"sku": SUBS, "purchaseToken": "tok-sub-on"},
    )
    assert r.status_code == 403, r.text
    assert "not bound" in r.json()["detail"]


def test_strict_onetime_without_binding_rejected(binding_on, monkeypatch):
    _mock_onetime(monkeypatch, obfuscated=None)
    u = _linked_user()
    r = client.post(
        VERIFY,
        headers=_h(u["access_token"]),
        json={"sku": ONETIME, "purchaseToken": "tok-one-on"},
    )
    assert r.status_code == 403, r.text


# ============================================================
# 3) 바인딩 값이 있는 경우 (모드 무관)
# ============================================================

def test_strict_subscription_with_matching_binding_passes(binding_on, monkeypatch):
    u = _linked_user()
    _mock_subscription(monkeypatch, obfuscated=u["user"]["id"])
    r = client.post(
        VERIFY,
        headers=_h(u["access_token"]),
        json={"sku": SUBS, "purchaseToken": "tok-sub-match"},
    )
    assert r.status_code == 200, r.text


def test_strict_onetime_with_matching_binding_passes(binding_on, monkeypatch):
    u = _linked_user()
    _mock_onetime(monkeypatch, obfuscated=u["user"]["id"])
    r = client.post(
        VERIFY,
        headers=_h(u["access_token"]),
        json={"sku": ONETIME, "purchaseToken": "tok-one-match"},
    )
    assert r.status_code == 200, r.text


def test_other_account_binding_rejected_even_when_off(binding_off, monkeypatch):
    """타 계정 바인딩은 기본 모드에서도 403."""
    _mock_subscription(monkeypatch, obfuscated="00000000-0000-4000-8000-000000000000")
    u = _linked_user()
    r = client.post(
        VERIFY,
        headers=_h(u["access_token"]),
        json={"sku": SUBS, "purchaseToken": "tok-sub-other"},
    )
    assert r.status_code == 403
    assert "another account" in r.json()["detail"]


# ============================================================
# 4) 스위치 파싱
# ============================================================

@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on", " 1 "])
def test_require_binding_switch_on_values(fresh_auth, value):
    from app.api.v1.endpoints.billing import _require_play_binding

    fresh_auth.setenv("SAJU_REQUIRE_PLAY_BINDING", value)
    assert _require_play_binding() is True


@pytest.mark.parametrize("value", ["", "0", "false", "no", "off", "anything"])
def test_require_binding_switch_off_values(fresh_auth, value):
    from app.api.v1.endpoints.billing import _require_play_binding

    fresh_auth.setenv("SAJU_REQUIRE_PLAY_BINDING", value)
    assert _require_play_binding() is False


def test_require_binding_switch_default_off(fresh_auth):
    from app.api.v1.endpoints.billing import _require_play_binding

    fresh_auth.delenv("SAJU_REQUIRE_PLAY_BINDING", raising=False)
    assert _require_play_binding() is False

