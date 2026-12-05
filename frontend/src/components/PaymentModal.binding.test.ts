// frontend/src/components/PaymentModal.binding.test.ts
//
// Play 결제 계정 바인딩(obfuscatedAccountId):
//  - requestPurchase 의 google 요청에 로그인 사용자 uuid 가 그대로 실리는지
//  - 익명/비uuid/과길이 값은 절대 실리지 않는지 (개인정보 유입 차단)
import { buildAndroidPurchaseRequest, playAccountBindingId } from "./PaymentModal";

const UUID = "3f1a9c2e-5b7d-4e08-9a41-6c2d8e7b1f30";
// 🔑 서버가 실제로 발급하는 형식: uuid.uuid4().hex (app/auth/repository.py:181)
const HEX32 = "3f1a9c2e5b7d4e089a416c2d8e7b1f30";

describe("playAccountBindingId", () => {
  it("서버가 실제 발급하는 uuid4().hex(32자) 를 그대로 돌려준다", () => {
    expect(playAccountBindingId({ id: HEX32, is_anonymous: false })).toBe(HEX32);
  });

  it("하이픈 표준 uuid 표기도 허용한다", () => {
    expect(playAccountBindingId({ id: UUID, is_anonymous: false })).toBe(UUID);
  });

  it("익명 계정은 null (구매 진입 자체가 막히므로 바인딩하지 않는다)", () => {
    expect(playAccountBindingId({ id: HEX32, is_anonymous: true })).toBeNull();
  });

  it("user 가 없으면 null", () => {
    expect(playAccountBindingId(null)).toBeNull();
    expect(playAccountBindingId(undefined)).toBeNull();
  });

  it("id 형식이 아니면 null (이메일/닉네임 등 개인정보 유입 차단)", () => {
    expect(playAccountBindingId({ id: "me@example.com", is_anonymous: false })).toBeNull();
    expect(playAccountBindingId({ id: "some-nickname", is_anonymous: false })).toBeNull();
    expect(playAccountBindingId({ id: "anon_user", is_anonymous: false })).toBeNull();
    expect(playAccountBindingId({ id: "", is_anonymous: false })).toBeNull();
  });

  it("64자를 넘으면 null (Play Billing 제약)", () => {
    const longId = `${UUID}${"a".repeat(64)}`;
    expect(longId.length).toBeGreaterThan(64);
    expect(playAccountBindingId({ id: longId, is_anonymous: false })).toBeNull();
  });

  it("앞뒤 공백은 제거한다", () => {
    expect(playAccountBindingId({ id: `  ${UUID}  `, is_anonymous: false })).toBe(UUID);
  });

  it("32자 hex + 익명 아님 → 실제 구매 요청에 그 값이 그대로 실린다", () => {
    const id = playAccountBindingId({ id: HEX32, is_anonymous: false });
    const req = buildAndroidPurchaseRequest("subs", "gyeol_premium_monthly", "tok", id);
    expect(req.request.google.obfuscatedAccountId).toBe(HEX32);
  });
});

describe("buildAndroidPurchaseRequest", () => {
  it("1회권: google 요청에 obfuscatedAccountId 를 넣는다", () => {
    const req = buildAndroidPurchaseRequest("onetime", "gyeol_onetime_credit", null, UUID);
    expect(req.type).toBe("in-app");
    expect(req.request.google).toEqual({
      skus: ["gyeol_onetime_credit"],
      obfuscatedAccountId: UUID,
    });
  });

  it("구독: skus/subscriptionOffers 를 유지하면서 obfuscatedAccountId 를 넣는다", () => {
    const req = buildAndroidPurchaseRequest("subs", "gyeol_premium_monthly", "offer-token-1", UUID);
    expect(req.type).toBe("subs");
    expect(req.request.google).toEqual({
      skus: ["gyeol_premium_monthly"],
      subscriptionOffers: [{ sku: "gyeol_premium_monthly", offerToken: "offer-token-1" }],
      obfuscatedAccountId: UUID,
    });
  });

  it("bindingId 가 없으면 필드를 아예 만들지 않는다 (서버 기본 동작 유지)", () => {
    const req = buildAndroidPurchaseRequest("onetime", "gyeol_onetime_credit", null, null);
    expect(req.request.google).toEqual({ skus: ["gyeol_onetime_credit"] });
    expect("obfuscatedAccountId" in req.request.google).toBe(false);
  });

  it("구독 + bindingId 없음 → 기존 요청 형태 그대로", () => {
    const req = buildAndroidPurchaseRequest("subs", "gyeol_premium_monthly", "tok", undefined);
    expect(req.request.google).toEqual({
      skus: ["gyeol_premium_monthly"],
      subscriptionOffers: [{ sku: "gyeol_premium_monthly", offerToken: "tok" }],
    });
    expect("obfuscatedAccountId" in req.request.google).toBe(false);
  });

  it("1회권 요청에는 구독 전용 필드가 섞이지 않는다", () => {
    const req = buildAndroidPurchaseRequest("onetime", "gyeol_onetime_credit", "ignored", UUID);
    expect(req.request.google.subscriptionOffers).toBeUndefined();
  });
});
