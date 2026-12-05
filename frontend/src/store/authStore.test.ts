import { useAuthStore, __resetAnonInFlight } from './authStore';
import { api, setAuthToken } from '../api/client';
import { storage } from './secureStore';

// Mock `api` client
jest.mock('../api/client', () => ({
  api: {
    anonymous: jest.fn(() => Promise.resolve({ access_token: 'new_anonymous_token', user: { id: 'anon_user', is_anonymous: true } })),
    me: jest.fn(() => Promise.resolve({ user: { id: 'guest_user', is_anonymous: false } })),
    loginTelegram: jest.fn(() => Promise.resolve({ access_token: 'tg_token', user: { id: 'tg_user', is_anonymous: false } })),
  },
  setAuthToken: jest.fn(),
}));

// Mock `secureStore`
jest.mock('./secureStore', () => ({
  storage: {
    getItem: jest.fn((key) => {
      if (key === 'saju.access_token') return Promise.resolve('test_token');
      if (key === 'saju.guest_token_backup') return Promise.resolve('guest_backup_token');
      return Promise.resolve(null);
    }),
    setItem: jest.fn(() => Promise.resolve()),
    deleteItem: jest.fn(() => Promise.resolve()),
  },
}));

// loginWithTelegram 은 "웹 환경"에서만 동작한다(Platform.OS !== 'web' 이면 throw).
// jest-expo 기본값은 ios 이므로 Platform 을 웹으로 고정한다.
// - react-native 의 Platform getter 는 Libraries/Utilities/Platform 의 default 를 재export 하므로
//   두 계층을 모두 모킹해야 authStore.ts 의 `Platform.OS` 가 'web' 이 된다.
// - expo-modules-core 도 Platform.select 를 쓰므로 select 를 함께 제공한다.
// - jest.mock 팩토리는 호이스팅되므로 외부 변수를 참조하지 않고 각자 생성한다.
jest.mock('react-native/Libraries/Utilities/Platform', () => ({
  __esModule: true,
  default: {
    OS: 'web',
    Version: 0,
    isTesting: true,
    isTV: false,
    select: (obj: any) => (obj && ('web' in obj ? obj.web : obj.default)),
  },
}));

jest.mock('react-native', () => {
  // ⚠️ 스프레드({...RN})는 lazy getter 를 즉시 평가해 TurboModule 오류를 낸다 →
  //    프로토타입을 유지한 새 객체로 Platform 만 덮어쓴다.
  const RN = jest.requireActual('react-native');
  const patched = Object.create(RN);
  patched.Platform = {
    OS: 'web',
    Version: 0,
    isTesting: true,
    isTV: false,
    select: (obj: any) => (obj && ('web' in obj ? obj.web : obj.default)),
  };
  return patched;
});

describe('authStore', () => {
  beforeEach(() => {
    // Reset Zustand store state before each test
    useAuthStore.setState({ user: null, ready: false, authError: null });
    __resetAnonInFlight(); // in-flight 락도 테스트 간에 초기화
    jest.clearAllMocks();
  });

  it('should set initial state correctly', () => {
    const user = useAuthStore.getState().user;
    expect(user).toBeNull();
  });

  describe('signOut', () => {
    it('should clear the user and token, then re-issue an anonymous token if no guest backup', async () => {
      // Set an initial authenticated user
      useAuthStore.setState({ user: { id: 'test_user', tier: 'free', is_anonymous: false, social_provider: null, social_subject: null, created_at: '2023-01-01T00:00:00Z', onetime_credits: 0 }, ready: true });
      // Make sure there's no guest backup token
      (storage.getItem as jest.Mock).mockImplementation((key: string) => {
        if (key === 'saju.access_token') return Promise.resolve('test_token');
        return Promise.resolve(null); // No guest backup
      });

      await useAuthStore.getState().signOut();

      expect(setAuthToken).toHaveBeenCalledWith(null); // Token cleared
      expect(useAuthStore.getState().user).toEqual({ id: 'anon_user', is_anonymous: true }); // New anonymous user
      expect(storage.deleteItem).toHaveBeenCalledWith('saju.access_token'); // Original token deleted
      expect(api.anonymous).toHaveBeenCalledTimes(1); // Anonymous token re-issued
      expect(storage.setItem).toHaveBeenCalledWith('saju.access_token', 'new_anonymous_token'); // New token saved
    });

    it('should restore guest token if available after signOut', async () => {
      // Set an initial authenticated user
      useAuthStore.setState({ user: { id: 'logged_in_user', tier: 'free', is_anonymous: false, social_provider: null, social_subject: null, created_at: '2023-01-01T00:00:00Z', onetime_credits: 0 }, ready: true });
      // Ensure guest backup token exists
      (storage.getItem as jest.Mock).mockImplementation((key: string) => {
        if (key === 'saju.access_token') return Promise.resolve('initial_token');
        if (key === 'saju.guest_token_backup') return Promise.resolve('guest_backup_token_to_restore');
        return Promise.resolve(null);
      });
      // Mock api.me to return a user for the restored guest token
      (api.me as jest.Mock).mockResolvedValueOnce({ user: { id: 'restored_guest', tier: 'free', is_anonymous: true, social_provider: null, social_subject: null, created_at: '2023-01-01T00:00:00Z', onetime_credits: 0 } });

      await useAuthStore.getState().signOut();

      expect(setAuthToken).toHaveBeenCalledWith(null); // Original token cleared first
      expect(setAuthToken).toHaveBeenCalledWith('guest_backup_token_to_restore'); // Guest token restored
      expect(useAuthStore.getState().user).toEqual({ id: 'restored_guest', is_anonymous: true, tier: 'free', social_provider: null, social_subject: null, created_at: '2023-01-01T00:00:00Z', onetime_credits: 0 }); // User updated to restored guest
      expect(storage.deleteItem).not.toHaveBeenCalledWith('saju.access_token'); // Original token is NOT deleted if guest backup is restored
      expect(storage.deleteItem).toHaveBeenCalledWith('saju.guest_token_backup'); // Backup token cleared after restore
      expect(api.me).toHaveBeenCalledTimes(1); // `api.me` called to get user for guest token
      expect(api.anonymous).not.toHaveBeenCalled(); // No anonymous re-issue if guest restored
      expect(storage.setItem).toHaveBeenCalledWith('saju.access_token', 'guest_backup_token_to_restore'); // Restored token saved as current
    });
  });

  describe('signInAnonymous', () => {
    it('should create an anonymous user and set the token', async () => {
      // Mock api.anonymous to return a full user object
      (api.anonymous as jest.Mock).mockResolvedValueOnce({ 
        access_token: 'new_anonymous_token', 
        user: { id: 'anon_user', tier: 'free', is_anonymous: true, social_provider: null, social_subject: null, created_at: '2023-01-01T00:00:00Z', onetime_credits: 0 }
      });
      await useAuthStore.getState().signInAnonymous();

      expect(api.anonymous).toHaveBeenCalledTimes(1);
      expect(setAuthToken).toHaveBeenCalledWith('new_anonymous_token');
      expect(storage.setItem).toHaveBeenCalledWith('saju.access_token', 'new_anonymous_token');
      expect(useAuthStore.getState().user).toEqual({ id: 'anon_user', is_anonymous: true, tier: 'free', social_provider: null, social_subject: null, created_at: '2023-01-01T00:00:00Z', onetime_credits: 0 });
      expect(useAuthStore.getState().ready).toBe(false); // signInAnonymous does not set ready to true
    });
  });

  describe('in-flight 싱글턴 락 (_anonInFlight)', () => {
    it('동시에 두 번 발급을 요청해도 네트워크 호출은 1회만 나간다', async () => {
      // 토큰 없음 → 두 호출 모두 "신규 발급" 경로로 진입
      (storage.getItem as jest.Mock).mockImplementation(() => Promise.resolve(null));

      // 같은 초에 2개 계정이 생기던 상황 재현
      await Promise.all([
        useAuthStore.getState().signInAnonymous(),
        useAuthStore.getState().signInAnonymous(),
      ]);

      expect(api.anonymous).toHaveBeenCalledTimes(1); // 🔑 핵심: 1회만
      expect(useAuthStore.getState().user).toEqual({ id: 'anon_user', is_anonymous: true });
    });

    it('bootstrap 과 signOut 이 겹쳐도 발급은 1회만', async () => {
      // 🔑 실제 비동기 지연을 넣어 "진짜로 겹치는" 상황을 만든다.
      // (즉시 resolve 하는 mock 은 bootstrap 이 첫 await 전에 끝나버려 겹침이 재현되지 않는다)
      const tick = () => new Promise<void>((r) => setTimeout(r, 5));
      (storage.getItem as jest.Mock).mockImplementation(async () => { await tick(); return null; });
      (storage.deleteItem as jest.Mock).mockImplementation(async () => { await tick(); });
      (storage.setItem as jest.Mock).mockImplementation(async () => { await tick(); });
      (api.anonymous as jest.Mock).mockImplementation(async () => {
        await tick();
        return { access_token: 'new_anonymous_token', user: { id: 'anon_user', is_anonymous: true } };
      });

      const boot = useAuthStore.getState().bootstrap();
      const out = useAuthStore.getState().signOut();
      await Promise.all([boot, out]);

      // bootstrap 이 발급을 진행하는 동안 signOut 이 같은 결과를 재사용한다.
      expect(api.anonymous).toHaveBeenCalledTimes(1);
      expect(useAuthStore.getState().ready).toBe(true);
      expect(useAuthStore.getState().user).toEqual({ id: 'anon_user', is_anonymous: true });
    });

    it('순차 실행(bootstrap 완료 후 signOut)은 락을 재사용하지 않는다', async () => {
      // 락은 "동시" 실행만 막는다. 시간차가 있는 재발급은 기존 동작(신규 발급)을 유지한다.
      (storage.getItem as jest.Mock).mockImplementation(() => Promise.resolve(null));

      await useAuthStore.getState().bootstrap();
      await useAuthStore.getState().signOut();

      expect(api.anonymous).toHaveBeenCalledTimes(2);
    });

    it('락은 실패 후 해제되어 다음 시도가 가능하다', async () => {
      (storage.getItem as jest.Mock).mockImplementation(() => Promise.resolve(null));
      (api.anonymous as jest.Mock).mockRejectedValueOnce(new Error('network'));

      await expect(useAuthStore.getState().signInAnonymous()).rejects.toThrow('network');

      await useAuthStore.getState().signInAnonymous();
      expect(api.anonymous).toHaveBeenCalledTimes(2);
    });
  });

  describe('loginWithTelegram', () => {
    beforeEach(() => {
      // window.Telegram.WebApp.initData 제공 (웹/미니앱 환경)
      (globalThis as any).window = {
        ...((globalThis as any).window ?? {}),
        Telegram: { WebApp: { initData: 'auth_date=1&user=u&hash=abc' } },
      };
      (storage.getItem as jest.Mock).mockImplementation((key: string) =>
        key === 'saju.access_token' ? Promise.resolve('current_guest_token') : Promise.resolve(null),
      );
    });

    it('저장된 현재 토큰을 setAuthToken 으로 실제 전송한다', async () => {
      await useAuthStore.getState().loginWithTelegram();

      // 요청 직전에 현재 토큰이 클라이언트에 세팅되어야 한다 (세션 재사용 → 새 계정 생성 방지)
      expect(setAuthToken).toHaveBeenCalledWith('current_guest_token');
      expect(api.loginTelegram).toHaveBeenCalledWith('auth_date=1&user=u&hash=abc');
      // 응답 토큰으로 교체 저장
      expect(storage.setItem).toHaveBeenCalledWith('saju.access_token', 'tg_token');
      expect(setAuthToken).toHaveBeenCalledWith('tg_token');
      expect(useAuthStore.getState().user).toEqual({ id: 'tg_user', is_anonymous: false });
    });

    it('저장된 토큰이 없으면 null 을 세팅하지 않는다', async () => {
      (storage.getItem as jest.Mock).mockImplementation(() => Promise.resolve(null));
      await useAuthStore.getState().loginWithTelegram();
      expect(setAuthToken).not.toHaveBeenCalledWith(null);
      expect(api.loginTelegram).toHaveBeenCalledTimes(1);
    });
  });
});
