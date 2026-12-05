import { useEffect, useRef, useState } from "react";
import { useTelegramUX } from "@/hooks/useTelegramUX";
import { Stack } from "expo-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { SafeAreaProvider } from "react-native-safe-area-context";
import { StatusBar } from "expo-status-bar";
import * as SplashScreen from "expo-splash-screen";
// 17번째 줄에 있던 Platform을 여기로 올렸습니다.
import { View, ActivityIndicator, StyleSheet, Platform } from "react-native"; 
import { useAuthStore } from "@/store/authStore";
import { useProfileStore } from "@/store/profileStore";
import { useLanguageStore } from "@/store/languageStore";
import { useAppUpdateStore } from "@/store/appUpdateStore";
import { AppUpdateGate } from "@/components/AppUpdateGate";
import { colors } from "@/theme";

// [TMA] 텔레그램 SDK 로드 (웹 브라우저에서만 실행되도록 변경)
if (Platform.OS === "web") {
  const script = document.createElement("script");
  script.src = "https://telegram.org/js/telegram-web-app.js";
  script.async = false;
  document.head.appendChild(script);
}

// 앱 준비될 때까지 스플래시 화면 유지
SplashScreen.preventAutoHideAsync().catch(() => {});

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 60_000, retry: 1 } },
});

export default function RootLayout() {
  // ... (이하 기존 코드는 그대로 두시면 됩니다)
  useTelegramUX();
  useEffect(() => {
    if (typeof document !== "undefined" && Platform.OS === "web") {
      const style = document.createElement("style");
      style.innerHTML = `
        body, div, span, p, h1, h2, h3, h4, h5, h6, input, textarea, button, a, li, label {
          font-family: "Malgun Gothic", "Apple SD Gothic Neo", "Noto Sans KR", sans-serif !important;
        }
      `;
      document.head.appendChild(style);
      return () => { document.head.removeChild(style); };
    }
  }, []);

  const bootstrap = useAuthStore((s) => s.bootstrap);
  const loadProfile = useProfileStore((s) => s.loadProfile);
  const loadLang = useLanguageStore((s) => s.loadLang);
  const [appReady, setAppReady] = useState(false);
  // bootstrap 1회 실행 가드 (StrictMode 이중 이펙트 / 재렌더 방어)
  const bootstrappedRef = useRef(false);

  useEffect(() => {
    if (typeof window !== "undefined" && (window as any).Telegram?.WebApp) {
      const tg = (window as any).Telegram.WebApp;
      tg.ready();
      tg.expand();
      tg.disableVerticalSwipes?.();
    }
  }, []);

  useEffect(() => {
    // 💡 bootstrap 은 앱 시작 시 1회만. (StrictMode 이중 이펙트 / 리렌더로
    //    prepare() 가 두 번 돌면 "토큰 없는" 상태에서 익명 계정이 2개 생긴다)
    if (bootstrappedRef.current) return;
    bootstrappedRef.current = true;

    async function prepare() {
      try {
        // 🔒 강제 업데이트: 계정 발급(bootstrap)보다 **먼저** 서버 정책을 확인한다.
        //    실패/타임아웃/응답 이상이면 check() 가 null 을 돌려주고 정상 진행(fail-open).
        const blocked = await useAppUpdateStore.getState().check();
        if (blocked) {
          // 차단: 계정 발급·프로필 로드 등 어떤 API 호출도 하지 않는다.
          // 스플래시를 내려 차단 화면이 보이게 한다.
          SplashScreen.hideAsync().catch(() => {});
          return;
        }
        await bootstrap();
        await Promise.all([loadLang(), loadProfile()]);
      } catch (e) {
        console.warn("Initialization error:", e);
      } finally {
        setAppReady(true);
        SplashScreen.hideAsync().catch(() => {});
      }
    }
    prepare();
  }, [bootstrap, loadProfile, loadLang]);

  // 업데이트가 필요하면 전체 화면 차단(다른 화면 렌더 금지).
  const upgrade = useAppUpdateStore((s) => s.upgrade);
  if (upgrade && Platform.OS === "android") {
    return (
      <SafeAreaProvider>
        <AppUpdateGate />
      </SafeAreaProvider>
    );
  }

  if (!appReady) {
    return (
      <View style={styles.loadingContainer}>
        <ActivityIndicator size="large" color={colors.primary} />
      </View>
    );
  }

  return (
    <SafeAreaProvider>
      <QueryClientProvider client={queryClient}>
        <StatusBar style="dark" />
        <Stack screenOptions={{ headerShown: false }}>
          <Stack.Screen name="index" />
          <Stack.Screen name="birth-input" options={{ title: "", headerShown: true }} />
          <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
        </Stack>
      </QueryClientProvider>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  loadingContainer: {
    flex: 1,
    justifyContent: "center",
    alignItems: "center",
    backgroundColor: "#ffffff",
  },
});