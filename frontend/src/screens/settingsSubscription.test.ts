// frontend/src/screens/settingsSubscription.test.ts
//
// 구독 관리 버튼의 결제 채널 판별 로직.
// 구매 내역(platform/product_id)으로 채널을 결정하고, 구글 **구독** 결제가 있는 경우에만
// Play 스토어 구독 관리 화면을 연다. (구글 1회권만 있는 사용자는 구글 구독자로 보지 않는다.)
import {
  hasGoogleSubscription,
  purchaseChannel,
} from "../../app/(tabs)/settings";

describe("purchaseChannel", () => {
  it("구글 플레이 결제(platform)는 google", () => {
    expect(purchaseChannel({ platform: "google_play", product_id: "gyeol_premium_monthly" })).toBe("google");
    expect(purchaseChannel({ platform: "android", product_id: "gyeol_onetime_credit" })).toBe("google");
    expect(purchaseChannel({ platform: "Google_Play" })).toBe("google");
  });

  it("과거 데이터처럼 platform이 없어도 구글 상품 ID면 google", () => {
    expect(purchaseChannel({ platform: null, product_id: "gyeol_premium_monthly" })).toBe("google");
    expect(purchaseChannel({ platform: "", product_id: "gyeol_onetime_credit" })).toBe("google");
  });

  it("텔레그램 Stars 결제는 telegram", () => {
    expect(purchaseChannel({ platform: "telegram", product_id: "stars_sub" })).toBe("telegram");
    expect(purchaseChannel({ platform: "telegram_stars", product_id: "stars_onetime" })).toBe("telegram");
    expect(purchaseChannel({ platform: null, product_id: "stars_sub" })).toBe("telegram");
  });

  it("그 외(레몬 스퀴지 등)는 web", () => {
    expect(purchaseChannel({ platform: "lemon_squeezy", product_id: "lemon_sub" })).toBe("web");
    expect(purchaseChannel({ platform: "web", product_id: "lemon_onetime" })).toBe("web");
    expect(purchaseChannel({})).toBe("web");
  });
});

describe("hasGoogleSubscription", () => {
  it("구글 구독(gyeol_premium_monthly) 결제가 있으면 true", () => {
    expect(
      hasGoogleSubscription([
        { platform: "google_play", product_id: "gyeol_premium_monthly" },
      ]),
    ).toBe(true);
  });

  it("구글 1회권만 있으면 false (구독자가 아님)", () => {
    expect(
      hasGoogleSubscription([
        { platform: "google_play", product_id: "gyeol_onetime_credit" },
        { platform: "google_play", product_id: "gyeol_onetime_credit" },
      ]),
    ).toBe(false);
  });

  it("다른 채널 구독/1회권만 있으면 false", () => {
    expect(
      hasGoogleSubscription([
        { platform: "telegram", product_id: "stars_sub" },
        { platform: "lemon_squeezy", product_id: "lemon_onetime" },
      ]),
    ).toBe(false);
    expect(hasGoogleSubscription([])).toBe(false);
  });

  it("구글 1회권과 구글 구독이 섞여 있으면 true", () => {
    expect(
      hasGoogleSubscription([
        { platform: "google_play", product_id: "gyeol_onetime_credit" },
        { platform: "google_play", product_id: "gyeol_premium_monthly" },
      ]),
    ).toBe(true);
  });
});
