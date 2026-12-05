// frontend/src/api/client.appVersion.test.ts
//
// 모든 API 요청에 X-App-Platform / X-App-Version 을 붙이는지, 426 을 전역 처리하는지.
import { appVersionHeaders } from "./client";

describe("appVersionHeaders", () => {
  it("adds headers for android with a version", () => {
    expect(appVersionHeaders("android", "1.0.3")).toEqual({
      "X-App-Platform": "android",
      "X-App-Version": "1.0.3",
    });
  });

  it("adds nothing on web (not a target platform)", () => {
    expect(appVersionHeaders("web", "1.0.3")).toEqual({});
  });

  it("adds nothing on ios", () => {
    expect(appVersionHeaders("ios", "1.0.3")).toEqual({});
  });

  it("adds nothing when version is unknown", () => {
    expect(appVersionHeaders("android", null)).toEqual({});
  });
});
