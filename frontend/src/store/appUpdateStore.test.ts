// frontend/src/store/appUpdateStore.test.ts
//
// 강제 업데이트: 버전 비교 / fail-open / 426 처리 / 웹 비활성
//
// jest 환경에서 react-native 모듈 mock 이 일관되게 적용되지 않으므로,
// 스토어가 제공하는 __setPlatformForTest 로 플랫폼을 주입한다.
import {
  __setPlatformForTest,
  compareVersions,
  isBelowMinimum,
  isNativeAndroid,
  openStore,
  parseVersion,
  useAppUpdateStore,
} from "./appUpdateStore";

jest.mock("expo-constants", () => ({
  __esModule: true,
  // 현재 앱 버전 (테스트 기준). 1.0.3 기준으로 차단/통과를 판정한다.
  default: { expoConfig: { version: "1.0.3" } },
}));

const setOS = (os: string | null) => __setPlatformForTest(os);

describe("version compare", () => {
  it("parses numeric components", () => {
    expect(parseVersion("1.0.4")).toEqual([1, 0, 4]);
    expect(parseVersion(" 1.2 ")).toEqual([1, 2]);
  });

  it("rejects invalid input", () => {
    for (const bad of ["", "  ", "v1.0", "1.0-beta", "1..0", "a", null, undefined, 1.2]) {
      expect(parseVersion(bad)).toBeNull();
    }
  });

  it("compares numerically, not as strings (1.0.10 > 1.0.9)", () => {
    expect("1.0.10" < "1.0.9").toBe(true); // 문자열 비교는 잘못된 방식
    expect(compareVersions("1.0.10", "1.0.9")).toBe(1);
    expect(compareVersions("1.0.9", "1.0.10")).toBe(-1);
  });

  it("treats different component counts as zero-padded", () => {
    expect(compareVersions("1.0", "1.0.0")).toBe(0);
    expect(compareVersions("1.2", "1.10")).toBe(-1);
  });

  it("returns null when either side is invalid", () => {
    expect(compareVersions("bad", "1.0.0")).toBeNull();
    expect(compareVersions("1.0.0", null)).toBeNull();
  });

  it("isBelowMinimum is fail-open on bad input", () => {
    expect(isBelowMinimum("1.0.3", "1.0.4")).toBe(true);
    expect(isBelowMinimum("1.0.4", "1.0.4")).toBe(false);
    expect(isBelowMinimum(null, "1.0.4")).toBe(false);
    expect(isBelowMinimum("bad", "1.0.4")).toBe(false);
  });
});

describe("isNativeAndroid", () => {
  afterEach(() => setOS(null));

  it("is true only for android", () => {
    setOS("android");
    expect(isNativeAndroid()).toBe(true);
    setOS("ios");
    expect(isNativeAndroid()).toBe(false);
    setOS("web");
    expect(isNativeAndroid()).toBe(false);
  });
});

describe("useAppUpdateStore.check (서버 정책 확인)", () => {
  const OLD_ENV = process.env.EXPO_PUBLIC_API_BASE_URL;

  function mockFetch(body: any, ok = true, status = 200) {
    const fn = jest.fn(() =>
      Promise.resolve({ ok, status, json: () => Promise.resolve(body) }),
    );
    (globalThis as any).fetch = fn;
    return fn;
  }

  beforeEach(() => {
    setOS("android");
    process.env.EXPO_PUBLIC_API_BASE_URL = "http://api.test/api/v1";
    useAppUpdateStore.getState().reset();
  });

  afterAll(() => {
    process.env.EXPO_PUBLIC_API_BASE_URL = OLD_ENV;
    setOS(null);
  });

  it("blocks when current version < min_version", async () => {
    mockFetch({ android: { min_version: "1.0.4", store_url: "market://x" } });
    const blocked = await useAppUpdateStore.getState().check();
    expect(blocked).not.toBeNull();
    expect(blocked!.min_version).toBe("1.0.4");
    expect(useAppUpdateStore.getState().upgrade!.min_version).toBe("1.0.4");
  });

  it("passes when current version >= min_version", async () => {
    mockFetch({ android: { min_version: "1.0.3" } }); // 앱 버전 1.0.3
    expect(await useAppUpdateStore.getState().check()).toBeNull();
    expect(useAppUpdateStore.getState().upgrade).toBeNull();
  });

  it("passes when current version is newer than minimum (numeric compare)", async () => {
    mockFetch({ android: { min_version: "1.0.2" } }); // 앱 1.0.3 > 1.0.2
    expect(await useAppUpdateStore.getState().check()).toBeNull();
  });

  it("compares 1.0.10 vs 1.0.9 numerically in check()", async () => {
    // 앱 버전 mock 을 1.0.10 으로 바꿔 재검증한다(문자열 비교라면 차단될 값).
    jest.resetModules();
    jest.doMock("expo-constants", () => ({
      __esModule: true,
      default: { expoConfig: { version: "1.0.10" } },
    }));
    const mod = require("./appUpdateStore");
    mod.__setPlatformForTest("android");
    (globalThis as any).fetch = jest.fn(() =>
      Promise.resolve({
        ok: true,
        status: 200,
        json: () => Promise.resolve({ android: { min_version: "1.0.9" } }),
      }),
    );
    expect(await mod.useAppUpdateStore.getState().check()).toBeNull();
    jest.dontMock("expo-constants");
  });

  it("fails open when android policy is null (feature off)", async () => {
    mockFetch({ android: null });
    expect(await useAppUpdateStore.getState().check()).toBeNull();
  });

  it("fails open on network error", async () => {
    (globalThis as any).fetch = jest.fn(() => Promise.reject(new Error("network")));
    expect(await useAppUpdateStore.getState().check()).toBeNull();
  });

  it("fails open on non-ok response", async () => {
    mockFetch(null, false, 500);
    expect(await useAppUpdateStore.getState().check()).toBeNull();
  });

  it("fails open on malformed response", async () => {
    mockFetch({ android: { min_version: "not-a-version" } });
    expect(await useAppUpdateStore.getState().check()).toBeNull();
    mockFetch({ something: "else" });
    expect(await useAppUpdateStore.getState().check()).toBeNull();
  });

  it("fails open on invalid JSON", async () => {
    (globalThis as any).fetch = jest.fn(() =>
      Promise.resolve({
        ok: true,
        status: 200,
        json: () => Promise.reject(new Error("bad json")),
      }),
    );
    expect(await useAppUpdateStore.getState().check()).toBeNull();
  });

  it("fails open when API base url is missing", async () => {
    delete process.env.EXPO_PUBLIC_API_BASE_URL;
    const fn = mockFetch({ android: { min_version: "99.0.0" } });
    expect(await useAppUpdateStore.getState().check()).toBeNull();
    expect(fn).not.toHaveBeenCalled();
  });

  it("does nothing (no fetch) on web", async () => {
    setOS("web");
    const fn = mockFetch({ android: { min_version: "99.0.0" } });
    expect(await useAppUpdateStore.getState().check()).toBeNull();
    expect(fn).not.toHaveBeenCalled();
    expect(useAppUpdateStore.getState().upgrade).toBeNull();
  });

  it("does nothing (no fetch) on ios", async () => {
    setOS("ios");
    const fn = mockFetch({ android: { min_version: "99.0.0" } });
    expect(await useAppUpdateStore.getState().check()).toBeNull();
    expect(fn).not.toHaveBeenCalled();
  });
});

describe("requireUpgrade (426 전역 처리)", () => {
  beforeEach(() => {
    setOS("android");
    useAppUpdateStore.getState().reset();
  });
  afterAll(() => setOS(null));

  it("sets upgrade state on android", () => {
    useAppUpdateStore.getState().requireUpgrade({
      min_version: "2.0.0",
      store_url: "market://details?id=x",
    });
    expect(useAppUpdateStore.getState().upgrade!.min_version).toBe("2.0.0");
  });

  it("falls back to default store url when missing", () => {
    useAppUpdateStore.getState().requireUpgrade({ min_version: "2.0.0" });
    expect(useAppUpdateStore.getState().upgrade!.store_url).toMatch(/^market:\/\//);
  });

  it("is ignored on web (not a target platform)", () => {
    setOS("web");
    useAppUpdateStore.getState().requireUpgrade({ min_version: "2.0.0" });
    expect(useAppUpdateStore.getState().upgrade).toBeNull();
  });

  it("is ignored on ios", () => {
    setOS("ios");
    useAppUpdateStore.getState().requireUpgrade({ min_version: "2.0.0" });
    expect(useAppUpdateStore.getState().upgrade).toBeNull();
  });
});

describe("타임아웃 / fail-open", () => {
  it("uses a 10s timeout for /app-config (cold start 여유)", async () => {
    setOS("android");
    process.env.EXPO_PUBLIC_API_BASE_URL = "http://api.test/api/v1";
    useAppUpdateStore.getState().reset();

    // setTimeout 에 전달된 지연시간을 캡처한다.
    const delays: number[] = [];
    const realSetTimeout = globalThis.setTimeout;
    (globalThis as any).setTimeout = (fn: any, ms?: number, ...rest: any[]) => {
      delays.push(Number(ms));
      return (realSetTimeout as any)(fn, ms, ...rest);
    };
    try {
      (globalThis as any).fetch = jest.fn(() =>
        Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ android: null }) }),
      );
      await useAppUpdateStore.getState().check();
    } finally {
      (globalThis as any).setTimeout = realSetTimeout;
      setOS(null);
    }

    expect(delays).toContain(10000);
    expect(delays).not.toContain(5000);
  });

  it("stays fail-open when the request rejects on timeout", async () => {
    setOS("android");
    process.env.EXPO_PUBLIC_API_BASE_URL = "http://api.test/api/v1";
    useAppUpdateStore.getState().reset();
    (globalThis as any).fetch = jest.fn(() => Promise.reject(new Error("AbortError")));
    expect(await useAppUpdateStore.getState().check()).toBeNull();
    expect(useAppUpdateStore.getState().upgrade).toBeNull();
    setOS(null);
  });
});

describe("openStore", () => {
  it("opens the store url directly", async () => {
    const linking = { openURL: jest.fn(() => Promise.resolve()) };
    await openStore("market://details?id=x", undefined, linking);
    expect(linking.openURL).toHaveBeenCalledWith("market://details?id=x");
  });

  it("falls back to https when market:// fails", async () => {
    const linking = {
      openURL: jest
        .fn()
        .mockRejectedValueOnce(new Error("no market"))
        .mockResolvedValueOnce(undefined),
    };
    await openStore("market://details?id=x", undefined, linking);
    expect(linking.openURL).toHaveBeenCalledTimes(2);
    expect(linking.openURL.mock.calls[1][0]).toContain("https://play.google.com");
  });
});


