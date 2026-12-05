// frontend/src/components/AppUpdateGate.tsx
//
// 강제 업데이트 차단 화면.
// - Android 에서만 노출된다(웹/미니앱은 대상 아님).
// - 전체 화면을 덮고, 뒤로가기로 우회할 수 없다.
import React, { useEffect } from "react";
import { BackHandler, Platform, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import { useT } from "@/i18n";
import { colors, radius, spacing } from "@/theme";
import { openStore, useAppUpdateStore } from "@/store/appUpdateStore";

export function AppUpdateGate() {
  const upgrade = useAppUpdateStore((s) => s.upgrade);
  const t = useT();

  // 뒤로가기로 화면을 벗어나지 못하게 한다 (Android).
  useEffect(() => {
    if (!upgrade || Platform.OS !== "android") return;
    const sub = BackHandler.addEventListener("hardwareBackPress", () => true);
    return () => sub.remove();
  }, [upgrade]);

  if (!upgrade || Platform.OS !== "android") return null;

  const onPress = async () => {
    try {
      await openStore(upgrade.store_url);
    } catch {
      alert(t("appUpdate.openFailed"));
    }
  };

  return (
    <View style={styles.overlay} accessibilityViewIsModal>
      <View style={styles.card}>
        <Text style={styles.emoji}>⬆️</Text>
        <Text style={styles.title}>{t("appUpdate.title")}</Text>
        <Text style={styles.body}>{t("appUpdate.body")}</Text>
        {!!upgrade.min_version && (
          <Text style={styles.version}>
            {t("appUpdate.minVersion", { version: upgrade.min_version })}
          </Text>
        )}
        <TouchableOpacity style={styles.button} onPress={onPress} accessibilityRole="button">
          <Text style={styles.buttonText}>{t("appUpdate.cta")}</Text>
        </TouchableOpacity>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  overlay: {
    position: "absolute",
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: colors.bg,
    justifyContent: "center",
    alignItems: "center",
    padding: spacing.lg,
    zIndex: 9999,
    elevation: 9999,
  },
  card: { width: "100%", maxWidth: 360, alignItems: "center" },
  emoji: { fontSize: 56, marginBottom: spacing.md },
  title: {
    fontSize: 22,
    fontWeight: "700",
    color: colors.text,
    marginBottom: spacing.sm,
    textAlign: "center",
  },
  body: {
    fontSize: 15,
    color: colors.textMuted,
    textAlign: "center",
    lineHeight: 22,
    marginBottom: spacing.sm,
  },
  version: { fontSize: 13, color: colors.textMuted, marginBottom: spacing.lg },
  button: {
    backgroundColor: colors.primary,
    paddingVertical: 14,
    paddingHorizontal: 24,
    borderRadius: radius.md,
    width: "100%",
    alignItems: "center",
  },
  buttonText: { color: colors.onPrimary, fontSize: 16, fontWeight: "700" },
});
