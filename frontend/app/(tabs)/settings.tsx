import { useLanguageStore, SupportedLang } from "@/store/languageStore";
import { useT } from "@/i18n";
import { useState, useEffect, useCallback } from "react";
import { View, Text, TouchableOpacity, StyleSheet, Alert, Platform, Linking, ScrollView } from "react-native";
import { Switch } from "react-native";
import { router, useFocusEffect } from "expo-router";
import { colors, spacing, radius } from "@/theme";
import { useAuthStore, refreshUser } from "@/store/authStore";
import { useProfileStore } from "@/store/profileStore";
import { usePoemStore } from "@/store/poemStore";
import { api } from "@/api/client";
import type { Purchase } from "../../types";
import { SocialLoginModal } from "@/components/SocialLoginModal";
import { PaymentModal } from "@/components/PaymentModal";

// ---- 결제 채널 판별 ----
// 구글 플레이 구독 상품 ID / 패키지명 (Play Console 등록값)
const PLAY_SUB_SKU = "gyeol_premium_monthly";
const PLAY_PACKAGE = "com.vectorlabs.gyeol";
// 구글 플레이 구독은 서버에서 취소할 수 없어 사용자가 Play 스토어의 구독 관리 화면에서 직접 해지/변경해야 한다.
const PLAY_SUBSCRIPTIONS_URL =
  `https://play.google.com/store/account/subscriptions?sku=${PLAY_SUB_SKU}&package=${PLAY_PACKAGE}`;

// 구매 내역(purchases) 한 건이 어느 채널 결제인지 분류한다.
// 표시 문구(productDetails)와 구독 관리 버튼이 **같은 기준**을 쓰도록 이 함수 하나로 모은다.
//  - platform: google_play/telegram/lemon_squeezy ... (과거 데이터는 android/play 일 수도 있음)
//  - product_id: 지급 경로가 기록한 상품 ID (gyeol_premium_monthly, stars_sub, lemon_sub ...)
export type PurchaseChannel = "google" | "telegram" | "web";

export function purchaseChannel(item: { platform?: string | null; product_id?: string | null }): PurchaseChannel {
  const plat = (item.platform || "").toLowerCase();
  const pid = (item.product_id || "").toLowerCase();
  // 과거 데이터 호환: 구글 상품 ID로도 구글 채널을 인식한다.
  if (/google|android|play/.test(plat) || pid === PLAY_SUB_SKU || pid === "gyeol_onetime_credit") return "google";
  if (/telegram|stars/.test(plat) || pid.startsWith("stars_")) return "telegram";
  return "web";
}

// 구매 내역상 구글 **구독**(gyeol_premium_monthly) 결제가 있는지.
// 구글 1회권(gyeol_onetime_credit)만 있는 사용자는 구글 구독자로 보지 않는다.
export function hasGoogleSubscription(purchases: Array<{ platform?: string | null; product_id?: string | null }>): boolean {
  return purchases.some(
    (p) => purchaseChannel(p) === "google" && (p.product_id || "").toLowerCase() === PLAY_SUB_SKU,
  );
}

export default function SettingsScreen() {
  const user = useAuthStore((s) => s.user);
  const t = useT();
  const signOut = useAuthStore((s) => s.signOut);
  const profile = useProfileStore((s) => s.profile);
  const clearProfile = useProfileStore((s) => s.clearProfile);
  const setCurrentPoem = usePoemStore((s) => s.setCurrentPoem);

  const [showLogin, setShowLogin] = useState(false);
  const [showPayment, setShowPayment] = useState(false);
  // 텔레그램 로그인 버튼 중복 클릭 가드 (동시 2회 요청 시 서버에 계정이 2개 생길 수 있음)
  const [isTgLoginLoading, setIsTgLoginLoading] = useState(false);
  const [purchases, setPurchases] = useState<Purchase[]>([]);
  // 구매 내역을 서버에서 한 번이라도 받았는지 (구독 관리 버튼이 로드 전 클릭에 대비)
  const [purchasesLoaded, setPurchasesLoaded] = useState(false);
  const [unlockedYears, setUnlockedYears] = useState<number[]>([]); // 1회권으로 열린 리포트 연도
  const yearUnlocked = unlockedYears.includes(new Date().getFullYear());
  const [upgradeAfterLogin, setUpgradeAfterLogin] = useState(false); // 로그인 후 결제창 띄울지 여부

  // ---- 구매 내역 ----
  // 처음에는 최신 N개만 보여주고 나머지는 "더보기"로 펼칩니다.
  const [showAllPurchases, setShowAllPurchases] = useState(false);

  // 구매 내역 한 줄의 표시 문구를 만든다: "상품명(결제 채널)"
  // - 상품 종류: item.kind 우선, 없으면 product_id로 추정 (예전 데이터의 google_sub, lemon_onetime 포함)
  // - 결제 채널: purchaseChannel() (platform 기준, google_play/android → 앱, telegram → 텔레그램, 그 외 → 웹)
  //   → 구독 관리 버튼도 같은 기준을 쓰므로 표시와 동작이 어긋나지 않는다.
  const productDetails = (item: Purchase) => {
    const pid = (item.product_id || "").toLowerCase();

    const channel = purchaseChannel(item);
    const channelKey = channel === "google"
      ? "settings.purchaseChannelApp"
      : channel === "telegram"
        ? "settings.purchaseChannelTelegram"
        : "settings.purchaseChannelWeb";

    let nameKey: string | null = null;
    // 1회권은 크레딧 모델로 단일화됨: 실제 product_id(lemon_onetime / gyeol_onetime_credit)로만 분류한다.
    // (과거 'deep_report' 애드온 상품명 매핑은 지급 경로가 없어 제거)
    if (item.kind === "subscription" || /sub|premium|monthly/.test(pid)) nameKey = "settings.purchaseSub";
    else if (item.kind === "onetime" || /onetime|credit|once/.test(pid)) nameKey = "settings.purchaseOnetime";

    const name = nameKey ? t(nameKey) : item.product_id; // 알 수 없는 상품은 ID 그대로
    let status = "";
    if (nameKey === "settings.purchaseSub" && item.expires_date) {
      const expires = new Date(item.expires_date);
      status = expires > new Date()
        ? ` (${t("settings.subscriptionStatusActive")} ~${expires.toLocaleDateString()})`
        : ` (${t("settings.subscriptionStatusExpired")})`;
    }

    return {
      name: `${t("settings.purchaseLabel", { name, channel: t(channelKey) })}${status}`,
      purchasedAt: new Date(item.purchased_at).toLocaleDateString(),
    };
  };

  const PURCHASE_PREVIEW_COUNT = 4;
  const visiblePurchases = showAllPurchases ? purchases : purchases.slice(0, PURCHASE_PREVIEW_COUNT);
  const hiddenPurchaseCount = Math.max(0, purchases.length - PURCHASE_PREVIEW_COUNT);

  const handleUpgrade = () => {
    if (!user) return;
    if (user.is_anonymous) {
      setUpgradeAfterLogin(true); // 업그레이드 목적으로 로그인 시도
      setShowLogin(true);
    } else {
      setShowPayment(true);
    }
  };

  // 단순히 계정만 연결하고 싶을 때
  const [isTgSubscribed, setIsTgSubscribed] = useState(false);
  const [isTgLoading, setIsTgLoading] = useState(false);
  const [isTgEnv, setIsTgEnv] = useState(false);

  // 화면이 그려진 후 텔레그램 SDK가 로드되었는지 확인
  
  // 화면에 들어올 때마다(결제/리포트 열람 후 돌아올 때 포함) 구매 내역과 열람 상태를 다시 불러온다.
  useFocusEffect(
    useCallback(() => {
      if (!user) return;
      api.getPurchases().then((res) => {
        if (res && res.purchases) setPurchases(res.purchases);
        const years = (res as any)?.unlocked_years;
        setUnlockedYears(Array.isArray(years) ? years.map(Number) : []);
        setPurchasesLoaded(true);
      }).catch((e) => console.warn("Failed to load purchases", e));
    }, [user])
  );

  useEffect(() => {
    if (typeof window !== "undefined") {
      // 텔레그램 SDK는 웹에서도 객체를 만들기 때문에, initData가 실제로 있는지 확인해야 함
      const tg = (window as any).Telegram?.WebApp;
      setIsTgEnv(!!tg?.initData && tg.initData.length > 0);
    }
  }, []);

  const handleTelegramToggle = async () => {
    const tg = (window as any).Telegram?.WebApp;
    if (!tg || !tg.initData) return;
    setIsTgLoading(true);
    try {
      const { storage } = await import("@/store/secureStore");
      const token = await storage.getItem("saju.access_token");
      const endpoint = isTgSubscribed ? "unregister" : "register";
      const res = await fetch(`https://saju-backend-787049663118.asia-northeast3.run.app/api/v1/telegram/${endpoint}`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Authorization": `Bearer ${token || ""}`,
        },
        body: JSON.stringify({ init_data: tg.initData, lang }),
      });
      if (!res.ok) {
        if (res.status === 409) throw new Error(t("settings.telegramPushNoProfile"));
        if (res.status === 403) throw new Error(t("settings.telegramPushAgeLimit"));
        throw new Error(t("settings.telegramPushError"));
      }
      setIsTgSubscribed(!isTgSubscribed);
    } catch (e: any) {
      // 서버/네트워크 오류는 이미 i18n 문구로 만들었고, 원문은 콘솔에만 남긴다.
      console.warn("Failed to toggle telegram subscription", e);
      alert(e?.message || t("settings.telegramPushError"));
    } finally {
      setIsTgLoading(false);
    }
  };

  const handleLinkAccount = () => {
    setUpgradeAfterLogin(false); // 단순 연동 목적
    setShowLogin(true);
  };

  const handleReset = () => {
    router.push("/birth-input");
  };

  const handleSignOut = async () => {
    const performSignOut = async () => {
      try {
        await signOut();
        // 🆕 프로필/시조 상태 완전 초기화 (이전 계정 데이터 제거)
        try { await clearProfile(); } catch {}
        try { setCurrentPoem(null as any, []); } catch {}
        // 🆕 웹은 풀 리로드 (모든 캐시 초기화, 확실한 로그아웃)
        if (Platform.OS === "web") {
          window.location.href = "/";
        } else {
          router.replace("/");
        }
      } catch (e: any) {
        // 원문(e.message)은 콘솔에만 남기고 사용자에게는 다국어 문구로 안내한다.
        console.warn("Failed to sign out", e);
        const msg = t("settings.logoutFail");
        if (Platform.OS === "web") alert(msg);
        else Alert.alert(t("common.notice"), msg);
      }
    };

    if (Platform.OS === "web") {
      if (confirm(t("settings.logoutConfirm"))) await performSignOut();
    } else {
      Alert.alert(
        t("settings.logout"),
        t("settings.logoutConfirm"),
        [
          { text: t("common.cancel"), style: "cancel" },
          { text: t("settings.logout"), style: "destructive", onPress: performSignOut },
        ]
      );
    }
  };

  const handleDeleteAccount = () => {
    const performDelete = async () => {
      try {
        await api.deleteAccount();
        await clearProfile();
        await signOut();
        router.replace("/");
      } catch (e: any) {
        // 서버의 영어 detail 원문은 사용자에게 보여 주지 않는다(콘솔에만 남김).
        console.warn("Failed to delete account", e);
        const msg = t("settings.deleteAccountFail");
        if (Platform.OS === "web") alert(msg);
        else Alert.alert(t("common.notice"), msg);
      }
    };

    if (Platform.OS === "web") {
      if (confirm(t("settings.deleteAccountConfirmWeb"))) performDelete();
    } else {
      Alert.alert(t("settings.deleteAccountOk"), t("settings.deleteAccountConfirm"), [
        { text: t("settings.deleteAccountCancel"), style: "cancel" },
        { text: t("settings.deleteAccountDelete"), style: "destructive", onPress: performDelete },
      ]);
    }
  };

  const handleManageSubscription = async () => {
    // 구매 내역이 아직 로드되지 않았을 수 있으므로 먼저 보장한다.
    // (로드 전에는 구글 구독자가 서버 404를 받아 "구독 없음"으로 잘못 안내된다.)
    let list = purchases;
    if (!purchasesLoaded) {
      try {
        const fresh = await api.getPurchases();
        if (fresh && Array.isArray(fresh.purchases)) {
          list = fresh.purchases;
          setPurchases(fresh.purchases);
        }
      } catch (e) {
        // 조회 실패 시 화면에 있던 목록(비어 있을 수 있음)으로 계속 진행한다.
        console.warn("Failed to load purchases", e);
      } finally {
        setPurchasesLoaded(true);
      }
    }

    // 1) 구글 플레이 구독자: 서버(/billing/portal)는 Lemon Squeezy 포털 기준이라 구글 구독은 열 수 없다.
    //    Play 스토어의 구독 관리 화면을 직접 연다. (시작일/갱신일/해지는 Play에서만 가능)
    if (hasGoogleSubscription(list)) {
      try {
        if (Platform.OS === "web") {
          window.location.href = PLAY_SUBSCRIPTIONS_URL;
        } else {
          await Linking.openURL(PLAY_SUBSCRIPTIONS_URL);
        }
      } catch (e) {
        console.warn("Failed to open Play subscriptions", e);
        alert(t("settings.subscriptionPortalFail"));
      }
      return;
    }

    // 2) 그 외(웹/텔레그램 등)는 기존 동작 유지: 서버가 채널에 맞는 URL(또는 telegram 안내)을 돌려준다.
    try {
      const res = await api.getPortalUrl();
      if (res?.provider === "telegram") {
        // 텔레그램 Stars 구독은 텔레그램 안에서 관리한다.
        alert(t("settings.subscriptionManageTelegram"));
        return;
      }
      if (!res?.url) {
        // 서버가 "구독 없음"을 의미하는 응답을 준 경우
        alert(t("settings.subscriptionNotFound"));
        return;
      }
      if (Platform.OS === "web") {
        window.location.href = res.url;
      } else {
        await Linking.openURL(res.url);
      }
    } catch (e: any) {
      // 서버의 영어 detail 원문은 사용자에게 보여 주지 않는다(콘솔에만 남김).
      console.warn("Failed to open subscription portal", e);
      const status = Number(e?.status);
      // 404 = 연결된 구독 없음(1회권 등) / 0·408 = 네트워크·타임아웃 / 5xx = 서버 오류
      const key =
        status === 404
          ? "settings.subscriptionNotFound"
          : status === 0 || status === 408
            ? "settings.subscriptionNetworkFail"
            : "settings.subscriptionServerFail";
      alert(t(key));
    }
  };

  const lang = useLanguageStore((s) => s.lang);
  const setLang = useLanguageStore((s) => s.setLang);

  const productLabel = (id: string) => {
    const keys: Record<string, string> = {
      stars_onetime: "settings.productStarsOnetime",
      stars_sub: "settings.productStarsSub",
      lemon_sub: "settings.productWebSub",
      lemon_onetime: "settings.productWebOnetime",
      gyeol_onetime_credit: "settings.productPlayOnetime",
      gyeol_premium_monthly: "settings.productPlaySub",
    };
    return keys[id] ? t(keys[id] as any) : id;
  };

  const formatBirthInfo = () => {
    if (!profile?.birth_date) return t("settings.birthNotSet");
    let info = profile.birth_date;
    if (profile.birth_time_mode === "exact" && profile.birth_time) {
      info += ` ${profile.birth_time.substring(0, 5)}`;
    } else if (profile.birth_time_mode === "noon") {
      info += t("settings.timeUnknownNoon");
    } else if (profile.birth_time_mode === "day_only") {
      info += t("settings.timeUnknownDayOnly");
    }
    if (profile.birth_location) {
      info += ` · ${profile.birth_location}`;
    }
    return info;
  };

  const getLoginProvider = () => {
    if (!user) return t("settings.loginNotSet");
    if (user.is_anonymous) return t("settings.loginAnonymous");
    
    // 💡 텔레그램 환경에서는 무조건 텔레그램으로 표시
    if (isTgEnv) {
      return t("settings.telegramLinked");
    }
    
    // 웹 환경에서는 기존 소셜 로그인 정보 표시
    const provider = user.social_provider
      ? user.social_provider.charAt(0).toUpperCase() + user.social_provider.slice(1)
      : "Social";
    return t("settings.loginSocial", { provider });
  };

  return (
    <ScrollView style={styles.container} contentContainerStyle={{ paddingBottom: 40 }}>
      {/* 1. 내 계정 정보 */}
      <View style={styles.profileBox}>
        <Text style={styles.sectionTitle}>{t("settings.accountInfo")}</Text>
        
        <View style={styles.row}>
          <Text style={styles.label}>{t("settings.loginAccount")}</Text>
          <Text style={styles.value}>{getLoginProvider()}</Text>
        </View>
        
        <View style={styles.row}>
          <Text style={styles.label}>{t("settings.birthInfo")}</Text>
          <Text style={[styles.value, { flexShrink: 1, textAlign: "right" }]}>
            {formatBirthInfo()}
          </Text>
        </View>

        <View style={styles.row}>
          <Text style={styles.label}>{t("settings.tier")}</Text>
          <Text style={[styles.value, { fontWeight: "bold", color: (user?.tier === "free" && (user?.onetime_credits ?? 0) === 0 && !yearUnlocked) ? colors.text : colors.primary }]}>
            {user?.tier === "premium" ? t("settings.tierPremium") :
             user?.tier === "subscription" ? t("settings.tierSubscription") :
             (user?.onetime_credits ?? 0) > 0 ? t("settings.creditsHeld", { count: user?.onetime_credits ?? 0 }) :
             yearUnlocked ? t("settings.yearReportUnlocked") :
             t("settings.tierFree")}
          </Text>
        </View>
      </View>

      {/* ⭐️ 게스트 상태: 텔레그램 환경이면 텔레그램 로그인 카드, 아니면 SNS 연동 카드 */}
      {user?.is_anonymous && (
        isTgEnv ? (
          <View style={[styles.profileBox, { backgroundColor: "#f0f8ff", borderColor: "#0088cc" }]}>
            <Text style={[styles.sectionTitle, { color: "#0088cc" }]}>{t("settings.telegramLoginTitle")}</Text>
            <Text style={{ fontSize: 14, color: colors.text, marginBottom: 12, lineHeight: 20 }}>
              {t("settings.telegramLoginDesc")}
            </Text>
            <TouchableOpacity 
              style={[styles.upgradeBtn, { backgroundColor: "#0088cc", opacity: isTgLoginLoading ? 0.6 : 1 }]} 
              disabled={isTgLoginLoading}
              onPress={async () => {
                if (isTgLoginLoading) return; // 연타 방어 (중복 익명 발급 방지)
                setIsTgLoginLoading(true);
                try {
                  await useAuthStore.getState().loginWithTelegram();
                  // loginWithTelegram 이 이미 user/토큰을 확정하므로 bootstrap(익명 재발급 가능) 대신
                  // 유저 정보만 새로고침한다.
                  await refreshUser();
                } catch (e: any) {
                  // 원문은 콘솔에만 남기고 사용자에게는 다국어 문구로 안내한다.
                  console.warn("Telegram login failed", e);
                  alert(t("settings.telegramLoginFail"));
                } finally {
                  setIsTgLoginLoading(false);
                }
              }}
            >
              <Text style={styles.upgradeBtnText}>{t("settings.telegramLoginCta")}</Text>
            </TouchableOpacity>
          </View>
        ) : (
          <View style={[styles.profileBox, { backgroundColor: colors.surface, borderColor: colors.primary }]}>
            <Text style={[styles.sectionTitle, { color: colors.primary }]}>{t("settings.linkAccountTitle")}</Text>
            <Text style={{ fontSize: 14, color: colors.text, marginBottom: 12, lineHeight: 20 }}>
              {t("settings.linkAccountDesc")}
            </Text>
            <TouchableOpacity style={styles.upgradeBtn} onPress={handleLinkAccount}>
              <Text style={styles.upgradeBtnText}>{t("settings.linkAccountCta")}</Text>
            </TouchableOpacity>
          </View>
        )
      )}

      {/* 2. 프리미엄 구독 관리 */}
      {!!user && user.tier !== "free" && (
        <View style={[styles.profileBox, { backgroundColor: colors.primary + "10", borderColor: colors.primary }]}>
          <Text style={[styles.sectionTitle, { color: colors.primary }]}>{t("settings.subscriptionManageTitle")}</Text>
          <Text style={{ fontSize: 14, color: colors.text, marginBottom: 12, lineHeight: 20 }}>
            {t("settings.subscriptionActive")}
          </Text>
          <TouchableOpacity style={styles.manageBtn} onPress={handleManageSubscription}>
            <Text style={styles.manageBtnText}>{t("settings.manageSubscription")}</Text>
          </TouchableOpacity>
        </View>
      )}

      {/* 3. 무료 유저 업그레이드 유도 */}
      {user?.tier === "free" && (user?.onetime_credits ?? 0) === 0 && (
        <View style={[styles.profileBox, { backgroundColor: colors.primary + "10", borderColor: colors.primary }]}>
          <Text style={[styles.sectionTitle, { color: colors.primary }]}>{t("settings.upgradeTitle")}</Text>
          <Text style={{ fontSize: 14, color: colors.text, marginBottom: 12, lineHeight: 20 }}>
            {t("settings.upgradeBody")}
          </Text>
          <TouchableOpacity style={styles.upgradeBtn} onPress={handleUpgrade}>
            <Text style={styles.upgradeBtnText}>{t("settings.upgradeCta")}</Text>
          </TouchableOpacity>
        </View>
      )}

      {/* 구매 내역 */}
      {purchases.length > 0 && (
        <View style={styles.profileBox}>
          <Text style={styles.sectionTitle}>{t("settings.purchaseHistory")}</Text>
          {visiblePurchases.map((item) => {
            const details = productDetails(item);
            return (
              <View key={item.id} style={styles.row}>
                <Text style={[styles.label, styles.purchaseName]}>{details.name}</Text>
                <Text style={styles.value}>{details.purchasedAt}</Text>
              </View>
            );
          })}
          {hiddenPurchaseCount > 0 && (
            <TouchableOpacity style={styles.moreBtn} onPress={() => setShowAllPurchases((v) => !v)}>
              <Text style={styles.moreBtnText}>
                {showAllPurchases
                  ? t("settings.purchaseCollapse")
                  : t("settings.purchaseViewMore", { count: hiddenPurchaseCount })}
              </Text>
            </TouchableOpacity>
          )}
        </View>
      )}

      {/* 4. 계정 액션 */}
      <View style={styles.list}>
        <TouchableOpacity style={styles.btn} onPress={handleReset}>
          <Text style={styles.btnText}>{t("settings.editBirthInfo")}</Text>
        </TouchableOpacity>
        
        <TouchableOpacity style={styles.btn} onPress={handleSignOut}>
          <Text style={styles.btnText}>{t("settings.logout")}</Text>
        </TouchableOpacity>
        
        <TouchableOpacity style={[styles.btn, styles.dangerBtn]} onPress={handleDeleteAccount}>
          <Text style={styles.dangerText}>{t("settings.deleteAccount")}</Text>
        </TouchableOpacity>
      </View>

      {/* 텔레그램 알림 스위치 */}
      {isTgEnv && (
        <View style={{ marginTop: 24, padding: 16, borderRadius: 12, borderWidth: 1, borderColor: "#0088cc", backgroundColor: "#f0f8ff" }}>
          <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}>
            <View style={{ flex: 1, marginRight: 10 }}>
              <Text style={{ fontSize: 16, fontWeight: "600", color: "#0088cc" }}>{t("settings.telegramPushTitle")}</Text>
              <Text style={{ fontSize: 12, color: colors.textMuted, marginTop: 4, lineHeight: 18 }}>
                {t("settings.telegramPushDesc")}
              </Text>
            </View>
            <Switch 
              value={isTgSubscribed} 
              onValueChange={handleTelegramToggle} 
              disabled={isTgLoading} 
            />
          </View>
        </View>
      )}

      {/* 5. 언어 설정 */}
      <View style={{ marginTop: 24, padding: 16, borderRadius: 12, borderWidth: 1, borderColor: colors.border }}>
        <Text style={{ fontSize: 16, fontWeight: "600", color: colors.text, marginBottom: 12 }}>{t("settings.language")}</Text>
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
          {([
            { key: "ko", label: "한국어" },
            { key: "en", label: "English" },
            { key: "ja", label: "日本語" },
            { key: "zh_cn", label: "简体中文" },
            { key: "es", label: "Español" },
          ] as { key: SupportedLang; label: string }[]).map((item) => (
            <TouchableOpacity
              key={item.key}
              onPress={() => setLang(item.key)}
              style={{ paddingVertical: 8, paddingHorizontal: 12, borderRadius: 8, borderWidth: 1,
                borderColor: lang === item.key ? colors.primary : colors.border }}
            >
              <Text style={{ color: lang === item.key ? colors.primary : colors.textMuted }}>{item.label}</Text>
            </TouchableOpacity>
          ))}
        </View>
      </View>

      <SocialLoginModal
        visible={showLogin}
        onClose={() => setShowLogin(false)}
        onSuccess={async () => {
          await useAuthStore.getState().bootstrap(); // 유저 정보 강제 갱신
          setShowLogin(false);
          if (upgradeAfterLogin) {
            setShowPayment(true);
          } else {
            const msg = t("settings.linkAccountSuccess");
            if (Platform.OS === "web") alert(msg);
            else Alert.alert(t("common.notice"), msg);
          }
        }}
      />
      <PaymentModal
        visible={showPayment}
        onClose={() => setShowPayment(false)}
        onRequireLogin={() => {
          setShowPayment(false);
          setUpgradeAfterLogin(true);
          setShowLogin(true);
        }}
      />
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: colors.bg, padding: spacing.lg },
  profileBox: { backgroundColor: colors.surface, padding: spacing.md, borderRadius: radius.md, marginBottom: spacing.md, borderWidth: 1, borderColor: colors.border },
  sectionTitle: { fontSize: 16, fontWeight: "700", color: colors.text, marginBottom: spacing.md },
  row: { flexDirection: "row", justifyContent: "space-between", marginBottom: spacing.sm, alignItems: "center" },
  label: { fontSize: 15, color: colors.textMuted },
  value: { fontSize: 15, fontWeight: "500", color: colors.text },
  list: { gap: spacing.sm },
  btn: { backgroundColor: colors.surface, padding: spacing.md, borderRadius: radius.md, borderWidth: 1, borderColor: colors.border, alignItems: "center" },
  btnText: { color: colors.text, fontSize: 16, fontWeight: "600" },
  dangerBtn: { borderColor: colors.danger },
  dangerText: { color: colors.danger, fontSize: 16, fontWeight: "600" },
  upgradeBtn: { backgroundColor: colors.primary, padding: 14, borderRadius: radius.md, alignItems: "center" },
  upgradeBtnText: { color: colors.onPrimary, fontSize: 16, fontWeight: "700" },
  manageBtn: { backgroundColor: colors.surface, padding: 14, borderRadius: radius.md, alignItems: "center", borderWidth: 1, borderColor: colors.primary },
  manageBtnText: { color: colors.primary, fontSize: 15, fontWeight: "600" },
  purchaseName: { flexShrink: 1, marginRight: spacing.sm },
  moreBtn: { alignItems: "center", paddingVertical: spacing.sm },
  moreBtnText: { fontSize: 14, fontWeight: "600", color: colors.primary },
});