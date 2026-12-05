import { create } from 'zustand';
import { Platform } from 'react-native';
import * as AppleAuthentication from 'expo-apple-authentication';
import * as AuthSession from 'expo-auth-session';
import * as Crypto from 'expo-crypto';
import * as WebBrowser from 'expo-web-browser';
import type { AuthResponse } from '../../types';
import { api, setAuthToken, ApiError } from '../api/client';
import { storage } from './secureStore';
import { useProfileStore } from "./profileStore";

declare var process: { env: Record<string, string | undefined> };

WebBrowser.maybeCompleteAuthSession();

const TOKEN_KEY = 'saju.access_token';
const GUEST_TOKEN_BACKUP_KEY = 'saju.guest_token_backup';

/**
 * 익명 계정 발급(bootstrap/signInAnonymous/signOut) 동시 실행 방지용 싱글턴 락.
 *
 * 익명 계정은 `POST /auth/anonymous` 호출 1회 = users 행 1개 이므로,
 * 같은 순간에 두 번 호출되면(StrictMode 이중 이펙트 · 같은 초 중복 탭 ·
 * 로그아웃 중복 클릭 등) 서버에 계정이 2개 생긴다.
 * 진행 중인 Promise 를 공유해 실제 네트워크 요청은 1회만 나가게 한다.
 * (모듈 스코프 변수 — 컴포넌트 재마운트/리렌더와 무관하게 공유된다)
 */
let _anonInFlight: Promise<User> | null = null;

/** 익명 계정을 (실행 중인 요청이 있으면 그 결과를) 반환한다. */
function issueAnonymousOnce(): Promise<User> {
  if (_anonInFlight) return _anonInFlight;
  const p = (async () => {
    const res = await api.anonymous();
    await storage.setItem(TOKEN_KEY, res.access_token);
    setAuthToken(res.access_token);
    return res.user;
  })();
  _anonInFlight = p;
  // 성공/실패 모두 락을 해제해야 다음 시도가 가능하다.
  p.then(
    () => { if (_anonInFlight === p) _anonInFlight = null; },
    () => { if (_anonInFlight === p) _anonInFlight = null; },
  );
  return p;
}

/**
 * 지금 진행 중인 발급(있으면)까지 재사용할 수 있도록 "즉시" 락을 선점한다.
 *
 * signOut 처럼 발급 전에 await 가 여러 번 끼는 흐름에서, 그 사이에 끝난 발급을
 * 놓치고 두 번째 요청을 보내는 것을 막는다. 선점한 시점에 진행 중인 발급이 없으면
 * 호출 시점에 새로 발급한다(아직 요청은 나가지 않고 await 시점에 실행).
 */
function claimAnonymousIssue(): Promise<User> {
  const pending = _anonInFlight;
  return pending ?? issueAnonymousOnce();
}

/** 테스트 격리용. 진행 중인 익명 발급 락을 비운다. */
export function __resetAnonInFlight(): void {
  _anonInFlight = null;
}

async function backupGuestToken(): Promise<void> {
  try {
    const existing = await storage.getItem(GUEST_TOKEN_BACKUP_KEY);
    if (existing) return;
    const current = await storage.getItem(TOKEN_KEY);
    if (current) await storage.setItem(GUEST_TOKEN_BACKUP_KEY, current);
  } catch (e) {
    console.warn('[backupGuestToken] failed:', e);
  }
}

type User = AuthResponse['user'];
type Provider = 'apple' | 'google' | 'kakao';

/**
 * 유저 정보(user)만 다시 불러옵니다.
 *
 * 💡 bootstrap() 은 토큰이 없거나 만료됐을 때 게스트 토큰을 새로 발급하는데,
 *    결제 완료 직후 호출되면 방금 지급된 크레딧/티어가 사라진 새 계정으로
 *    교체될 수 있습니다. 그래서 결제 후 갱신처럼 "유저 정보만 새로고침"이
 *    필요한 경우에는 안전한 refreshUser() 를 사용합니다.
 *    - 실패해도 기존 로그인 상태/유저 정보는 그대로 유지 (익명 재발급 금지)
 *    - 네트워크/서버 일시 오류는 최대 `retries` 회까지 재시도
 */
export const refreshUser = async (retries = 2): Promise<User | null> => {
  for (let attempt = 0; attempt <= retries; attempt++) {
    try {
      const me = await api.me();
      useAuthStore.setState({ user: me.user });
      return me.user;
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        // 토큰 만료/무효 → 자동 재발급하지 않음 (로그아웃 처리 전 상태 유지)
        console.warn('[refreshUser] token is no longer valid:', e.detail);
        return null;
      }
      if (attempt === retries) {
        console.warn('[refreshUser] failed:', e);
        return null;
      }
      await new Promise<void>((r) => setTimeout(r, 800 * (attempt + 1)));
    }
  }
  return null;
};

/**
 * 지갑 상태(티어/보유 크레딧 수)를 서버 응답으로 즉시 반영합니다.
 * (결제 완료 직후 화면이 바로 풀리도록 로컬 상태를 먼저 갱신)
 */
export const applyWalletSnapshot = (wallet: {
  tier?: string | null;
  is_premium?: boolean | null;
  onetime_credits?: number | null;
}) => {
  const current = useAuthStore.getState().user as any;
  if (!current) return;

  const next: any = { ...current };
  if (typeof wallet.onetime_credits === "number") {
    next.onetime_credits = wallet.onetime_credits;
  }
  if (wallet.is_premium === true) {
    next.tier = "premium";
  } else if (wallet.tier) {
    next.tier = wallet.tier;
  }
  useAuthStore.setState({ user: next });
};

async function getAppleIdentityToken(): Promise<string> {
  const credential = await AppleAuthentication.signInAsync({
    requestedScopes: [
      AppleAuthentication.AppleAuthenticationScope.FULL_NAME,
      AppleAuthentication.AppleAuthenticationScope.EMAIL,
    ],
  });
  if (!credential.identityToken) {
    throw new Error('Apple sign-in returned no identityToken');
  }
  return credential.identityToken;
}

async function getGoogleIdToken(): Promise<string> {
  const clientId = process.env.EXPO_PUBLIC_GOOGLE_CLIENT_ID;
  if (!clientId) {
    throw new Error('EXPO_PUBLIC_GOOGLE_CLIENT_ID is not set');
  }

  // 📱 앱(Android/iOS): 네이티브 구글 로그인
  if (Platform.OS !== 'web') {
    const { GoogleSignin } = require('@react-native-google-signin/google-signin');
    GoogleSignin.configure({ webClientId: clientId });
    await GoogleSignin.hasPlayServices({ showPlayServicesUpdateDialog: true });
    
    // 💡 핵심 수정 1: 기존 로그인 세션을 지우거나(signOut) 또는 강제 프롬프트를 위해 
    // GoogleSignin.signIn() 호출 전에 아래와 같이 처리하여 매번 계정을 고르게 유도합니다.
    try {
      await GoogleSignin.signOut(); // 이전에 로그인된 구글 세션 캐시 초기화
    } catch (e) {
      // 세션이 없는 경우 무시
    }

    const res = await GoogleSignin.signIn();
    if (res?.type === 'cancelled') {
      throw new Error('Google sign-in was cancelled');
    }
    const idToken = res?.data?.idToken ?? res?.idToken;
    if (!idToken) {
      throw new Error('Google sign-in returned no idToken');
    }
    return idToken;
  }

  // 🌐 웹: 기존 방식 유지 + prompt 파라미터 추가
  const redirectUri = AuthSession.makeRedirectUri();
  const nonce = await Crypto.randomUUID();
  const request = new AuthSession.AuthRequest({
    clientId,
    redirectUri,
    responseType: AuthSession.ResponseType.IdToken,
    scopes: ['openid', 'profile', 'email'],
    // 💡 핵심 수정 2: 웹 AuthSession 요청 시 extraParams에 prompt 추가
    extraParams: { 
      nonce, 
      prompt: 'select_account' 
    },
    usePKCE: false,
  });
  const discovery = await AuthSession.fetchDiscoveryAsync('https://accounts.google.com');
  const result = await request.promptAsync(discovery);
  if (result.type !== 'success' || !result.params?.id_token) {
    throw new Error('Google sign-in was cancelled or returned no id_token');
  }
  return result.params.id_token;
}

async function getKakaoAccessToken(): Promise<string> {
  // ⚠️ 카카오 로그인은 현재 비활성(SocialLoginModal 의 ENABLE_KAKAO_LOGIN=false).
  //    client_secret 은 **서버 전용** 값이라 EXPO_PUBLIC_* 으로 두면 앱 번들에 그대로
  //    인라인되어 유출된다. 따라서 여기서는 참조하지 않는다.
  //    다시 켤 때는 토큰 교환을 백엔드로 옮기고, 프론트는 인가 code 만 전달해야 한다.
  const clientId = process.env.EXPO_PUBLIC_KAKAO_CLIENT_ID;
  if (!clientId) {
    throw new Error('EXPO_PUBLIC_KAKAO_CLIENT_ID is not set');
  }
  const redirectUri = AuthSession.makeRedirectUri();
  const discovery: AuthSession.DiscoveryDocument = {
    authorizationEndpoint: 'https://kauth.kakao.com/oauth/authorize',
    tokenEndpoint: 'https://kauth.kakao.com/oauth/token',
  };
  const request = new AuthSession.AuthRequest({
    clientId,
    redirectUri,
    responseType: AuthSession.ResponseType.Code,
    scopes: ['profile_nickname', 'account_email'],
  });
  const result = await request.promptAsync(discovery);
  if (result.type !== 'success' || !result.params?.code) {
    throw new Error('Kakao sign-in was cancelled or returned no code');
  }
  const tokenResponse = await AuthSession.exchangeCodeAsync(
    {
      clientId,
      code: result.params.code,
      redirectUri,
      // client_secret 은 서버에서만 다룬다(프론트 번들 노출 금지).
    },
    discovery,
  );
  if (!tokenResponse.accessToken) {
    throw new Error('Kakao token exchange failed');
  }
  return tokenResponse.accessToken;
}

interface AuthState {
  user: User | null;
  ready: boolean;
  authError: string | null;
  bootstrap: () => Promise<void>;
  linkAccount: (provider: Provider) => Promise<void>;
  signInWithProvider: (provider: Provider) => Promise<void>;
  loginWithTelegram: () => Promise<void>;
  signInAnonymous: () => Promise<void>;
  signOut: () => Promise<void>;
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  ready: false,
  authError: null,
  bootstrap: async () => {
    const createAnonymous = async () => {
      // 중복 실행 방지: 진행 중인 발급이 있으면 그 결과를 재사용한다.
      const user = await issueAnonymousOnce();
      set({ user, ready: true, authError: null });
    };

    try {
      const t = await storage.getItem(TOKEN_KEY);

      if (!t) {
        await createAnonymous();
        return;
      }

      setAuthToken(t);
      try {
        const me = await api.me();
        set({ user: me.user, ready: true, authError: null });
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) {
          await createAnonymous();
        } else {
          throw e;
        }
      }
    } catch (e: any) {
      console.warn('[auth] bootstrap failed:', e);
      set({ ready: true, authError: e?.detail ?? e?.message ?? 'auth failed' });
    }
  },
  linkAccount: async (provider: Provider) => {
    let providerToken: string;
    if (provider === 'apple') {
      if (Platform.OS !== 'ios') {
        throw new Error('Apple sign-in is only available on iOS');
      }
      providerToken = await getAppleIdentityToken();
    } else if (provider === 'google') {
      providerToken = await getGoogleIdToken();
    } else {
      providerToken = await getKakaoAccessToken();
    }
    let res;
    try {
      res = await api.linkProvider(provider, providerToken); // ⚠️ api/client.ts 확인 필요
    } catch (e: any) {
      if (e instanceof ApiError && e.status === 409) {
        res = await api.loginProvider(provider, providerToken); // ⚠️ api/client.ts 확인 필요
      } else {
        throw e;
      }
    }
    await backupGuestToken();
    await storage.setItem(TOKEN_KEY, res.access_token);
    setAuthToken(res.access_token);
    set({ user: res.user });
    try { await useProfileStore.getState().loadProfile(); } catch {}
  },
  
  loginWithTelegram: async () => {
    // 📱 앱 환경 방어 코드 추가
    if (Platform.OS !== 'web') {
      throw new Error("Telegram login is only available on Web");
    }
    
    const tg = (window as any).Telegram?.WebApp;
    if (!tg || !tg.initData) throw new Error("Telegram environment not found");
    
    const currentToken = await storage.getItem(TOKEN_KEY);
    // 💡 현재 세션 토큰을 실제로 Authorization 헤더에 실어 보낸다.
    //   (이전에는 currentToken 을 읽기만 하고 버려서, 서버가 "세션 없음"으로 판단해
    //    이미 존재하는 익명 계정 대신 새 계정을 만드는 원인이 됐다.)
    //   api/client.ts 의 module-level 토큰이 아직 복원 전일 수 있으므로 여기서 명시적으로 지정한다.
    if (currentToken) setAuthToken(currentToken);
    const res = await api.loginTelegram(tg.initData);// ⚠️ api/client.ts 확인 필요
    await storage.setItem(TOKEN_KEY, res.access_token);
    setAuthToken(res.access_token);
    set({ user: res.user, ready: true });
    try { await useProfileStore.getState().loadProfile(); } catch {}
  },
  signInWithProvider: async (provider: Provider) => {
    let providerToken: string;
    if (provider === 'apple') {
      if (Platform.OS !== 'ios') {
        throw new Error('Apple sign-in is only available on iOS');
      }
      providerToken = await getAppleIdentityToken();
    } else if (provider === 'google') {
      providerToken = await getGoogleIdToken();
    } else {
      providerToken = await getKakaoAccessToken();
    }
    const res = await api.loginProvider(provider, providerToken); // ⚠️ api/client.ts 확인 필요
    await backupGuestToken();
    await storage.setItem(TOKEN_KEY, res.access_token);
    setAuthToken(res.access_token);
    set({ user: res.user });
    try { await useProfileStore.getState().loadProfile(); } catch {}
  },
  signInAnonymous: async () => {
    // 중복 실행 방지: bootstrap/signOut 과 겹쳐도 네트워크 요청은 1회만.
    const user = await issueAnonymousOnce();
    set({ user });
  },
  signOut: async () => {
    setAuthToken(null);
    set({ user: null });
    try { await useProfileStore.getState().clearProfile(); } catch {}

    const backup = await storage.getItem(GUEST_TOKEN_BACKUP_KEY);
    if (backup) {
      try {
        setAuthToken(backup);
        const me = await api.me();
        await storage.setItem(TOKEN_KEY, backup);
        await storage.deleteItem(GUEST_TOKEN_BACKUP_KEY);
        set({ user: me.user, ready: true, authError: null });
        try { await useProfileStore.getState().loadProfile(); } catch {}
        return;
      } catch (e) {
        console.warn('[signOut] guest restore failed, falling back:', e);
        await storage.deleteItem(GUEST_TOKEN_BACKUP_KEY);
      }
    }

    try {
      await storage.deleteItem(TOKEN_KEY);
      // 중복 실행 방지: 로그아웃 연타 / 풀 리로드 직후의 bootstrap 과 겹쳐도 1회만 발급.
      // (진행 중인 발급이 있으면 그 결과를 재사용)
      const user = await claimAnonymousIssue();
      set({ user, ready: true, authError: null });
      try { await useProfileStore.getState().loadProfile(); } catch {}
    } catch (e) {
      console.warn('[signOut] anonymous re-issue failed:', e);
    }
  },
}));