// frontend/src/store/appUpdateStore.ts
//
// 강제 업데이트(최소 앱 버전) 상태.
// - 네이티브(Android)에서만 동작. 웹/텔레그램 미니앱은 항상 통과.
// - 차단 판정은 서버(/app-config, 426)가 내려준다. 값은 코드에 하드코딩하지 않는다.
// - 호출 실패/타임아웃/응답 이상 → **차단하지 않는다(fail-open)**.
import { create } from "zustand";
import { Linking, Platform } from "react-native";
import Constants from "expo-constants";

export interface UpgradeInfo {
  min_version: string;
  latest_version?: string | null;
  store_url: string;
}

interface AppUpdateState {
  /** 차단 정보. null 이면 정상 진행 가능. */
  upgrade: UpgradeInfo | null;
  /** 앱 시작 시 1회 서버 정책 확인. 실패하면 null(진행). */
  check: () => Promise<UpgradeInfo | null>;
  /** 426 응답 등에서 전역으로 차단 상태를 켠다. */
  requireUpgrade: (info: Partial<UpgradeInfo>) => void;
  /** 테스트용 리셋. */
  reset: () => void;
}

const DEFAULT_STORE_URL = "market://details?id=com.vectorlabs.gyeol";
const DEFAULT_FETCH_TIMEOUT_MS = 10000; // 콜드 스타트(컨테이너 기동 + DB) 여유. 실패 시 fail-open.

/** 네이티브(Android)에서만 헤더/차단을 적용한다. */
export function isNativeAndroid(): boolean {
  return currentOS() === "android";
}

/**
 * 테스트용 플랫폼 오버라이드. null 이면 실제 Platform.OS 를 쓴다.
 * (jest 환경에서 react-native 모듈 mock 이 적용되지 않는 문제를 피하기 위함)
 */
let _platformOverride: string | null = null;
export function __setPlatformForTest(os: string | null): void {
  _platformOverride = os;
}
function currentOS(): string {
  return _platformOverride ?? Platform.OS;
}

/** 앱 버전 (app.json 의 expo.version → Constants). 알 수 없으면 null. */
export function appVersion(): string | null {
  const v =
    (Constants as any)?.expoConfig?.version ??
    (Constants as any)?.manifest2?.extra?.expoClient?.version ??
    (Constants as any)?.manifest?.version;
  return typeof v === "string" && v.trim() ? v.trim() : null;
}

/**
 * 앱 버전 코드/문자열을 숫자 컴포넌트로 파싱. '1.0.10' → [1,0,10].
 * 비정상이면 null (호출측 fail-open).
 */
export function parseVersion(value: unknown): number[] | null {
  if (typeof value !== "string") return null;
  const s = value.trim();
  if (!s || s.length > 32) return null;
  if (!/^\d+(\.\d+){0,3}$/.test(s)) return null;
  return s.split(".").map((p) => parseInt(p, 10));
}

/**
 * 숫자 컴포넌트 기반 비교. a>b → 1, a<b → -1, 같으면 0. 파싱 불가 → null.
 * (문자열 비교라면 "1.0.10" < "1.0.9" 가 되어 잘못 판정된다)
 */
export function compareVersions(a: unknown, b: unknown): number | null {
  const va = parseVersion(a);
  const vb = parseVersion(b);
  if (!va || !vb) return null;
  const width = Math.max(va.length, vb.length);
  for (let i = 0; i < width; i++) {
    const x = va[i] ?? 0;
    const y = vb[i] ?? 0;
    if (x > y) return 1;
    if (x < y) return -1;
  }
  return 0;
}

/** 현재 버전이 최소 버전 미만이면 true. 비교 불가면 false(fail-open). */
export function isBelowMinimum(current: unknown, minimum: unknown): boolean {
  const r = compareVersions(current, minimum);
  return r !== null && r < 0;
}

function normalizePolicy(android: any): UpgradeInfo | null {
  if (!android || typeof android !== "object") return null;
  const min = android.min_version;
  if (typeof min !== "string" || parseVersion(min) === null) return null;
  return {
    min_version: min,
    latest_version: typeof android.latest_version === "string" ? android.latest_version : null,
    store_url:
      typeof android.store_url === "string" && android.store_url
        ? android.store_url
        : DEFAULT_STORE_URL,
  };
}

export const useAppUpdateStore = create<AppUpdateState>((set) => ({
  upgrade: null,

  check: async () => {
    // 웹/텔레그램 미니앱은 대상 아님 → 서버 호출도 하지 않는다.
    if (!isNativeAndroid()) return null;
    try {
      const base = process.env.EXPO_PUBLIC_API_BASE_URL;
      if (!base) return null; // 설정 누락 → fail-open
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), DEFAULT_FETCH_TIMEOUT_MS);
      let res: Response;
      try {
        res = await fetch(`${base}/app-config`, {
          method: "GET",
          headers: { Accept: "application/json" },
          signal: controller.signal,
        });
      } finally {
        clearTimeout(timer);
      }
      if (!res.ok) return null; // 서버 오류 → fail-open
      const body: any = await res.json();
      const policy = normalizePolicy(body?.android);
      if (!policy) return null; // 기능 off 또는 응답 이상 → 진행
      const current = appVersion();
      if (!isBelowMinimum(current, policy.min_version)) return null;
      set({ upgrade: policy });
      return policy;
    } catch {
      // 네트워크 오류/타임아웃/파싱 실패 → 차단하지 않음
      return null;
    }
  },

  requireUpgrade: (info) => {
    // 426 응답 처리. 웹에서는 무시(웹은 대상 아님).
    if (!isNativeAndroid()) return;
    set({
      upgrade: {
        min_version: info.min_version ?? "",
        latest_version: info.latest_version ?? null,
        store_url: info.store_url || DEFAULT_STORE_URL,
      },
    });
  },

  reset: () => set({ upgrade: null }),
}));

/**
 * 스토어 열기: market:// 실패 시 https 폴백.
 */
export async function openStore(
  storeUrl: string,
  fallbackUrl = "https://play.google.com/store/apps/details?id=com.vectorlabs.gyeol",
  linking: { openURL: (u: string) => Promise<any> } = Linking,
): Promise<void> {
  try {
    await linking.openURL(storeUrl);
  } catch {
    await linking.openURL(fallbackUrl);
  }
}
