// frontend/src/components/sections/MbtiTemperamentCard.tsx
//
// 사주 기반 예상 기질(4축) 카드 — 결과 상단, 대조 카드 바로 위.
// ⚠️ 사용자 입력 MBTI 와 무관한 사주 판정 결과다(비교는 대조 카드에서 한다).
// ⚠️ '재미로 보는 해석' 고지는 항상 표시한다.
import { View, Text, TouchableOpacity, StyleSheet } from "react-native";
import { colors, spacing, radius } from "@/theme";
import { useT } from "@/i18n";
import type { MbtiTemperamentSection } from "../../../types";

type Props = {
  section?: MbtiTemperamentSection | null;
  hasContrast: boolean;
  onPressInput: () => void;
};

export function MbtiTemperamentCard({ section, hasContrast, onPressInput }: Props) {
  const t = useT();

  // 구버전 서버 응답(섹션 없음) — 화면이 깨지지 않게 아무것도 그리지 않는다.
  if (!section) return null;

  const axes = section.axes ?? [];

  return (
    <View style={styles.card}>
      <Text style={styles.kicker}>{t("mbtiTemperament.kicker")}</Text>
      <Text style={styles.headline}>{section.headline || ""}</Text>

      {axes.map((axis, idx) => (
        <View key={axis?.axis ?? idx} style={styles.axisBlock}>
          <Text style={styles.axisTitle}>{axis?.title || ""}</Text>
          {!!axis?.line && <Text style={styles.axisLine}>{axis.line}</Text>}
          {(axis?.evidence ?? []).slice(0, 2).map((text, i) => (
            <Text key={i} style={styles.evidence}>· {text}</Text>
          ))}
        </View>
      ))}

      {section.hour_signals_excluded && !!section.hourly_notice && (
        <Text style={styles.hourly}>{section.hourly_notice}</Text>
      )}

      {/* MBTI 미입력 — 비교 안내 + 입력 버튼 */}
      {!hasContrast && (
        <View style={styles.ctaBox}>
          <Text style={styles.ctaBody}>{t("mbtiTemperament.contrastCtaBody")}</Text>
          <TouchableOpacity
            style={styles.ctaButton}
            onPress={onPressInput}
            accessibilityRole="button"
          >
            <Text style={styles.ctaButtonText}>{t("mbtiTemperament.contrastCtaButton")}</Text>
          </TouchableOpacity>
        </View>
      )}

      <Text style={styles.disclaimer}>{section.disclaimer || t("mbtiTemperament.disclaimer")}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    margin: spacing.lg, marginBottom: 0, padding: spacing.md,
    backgroundColor: colors.surface, borderRadius: radius.md,
    borderWidth: 1, borderColor: colors.border,
  },
  kicker: { fontSize: 12, fontWeight: "700", color: colors.primary, marginBottom: 6 },
  headline: { fontSize: 17, fontWeight: "800", color: colors.text, lineHeight: 24, marginBottom: 8 },
  axisBlock: { marginBottom: spacing.sm },
  axisTitle: { fontSize: 12, fontWeight: "700", color: colors.textMuted, marginBottom: 2 },
  axisLine: { fontSize: 14, color: colors.text, lineHeight: 21 },
  evidence: { fontSize: 13, color: colors.textMuted, lineHeight: 19 },
  hourly: { fontSize: 12, color: colors.textMuted, marginTop: spacing.xs, lineHeight: 18 },
  ctaBox: {
    marginTop: spacing.sm, padding: spacing.sm, backgroundColor: colors.bgElevated,
    borderRadius: radius.md, borderWidth: 1, borderColor: colors.border,
  },
  ctaBody: { fontSize: 13, color: colors.textMuted, lineHeight: 19, marginBottom: spacing.sm },
  ctaButton: { backgroundColor: colors.primary, paddingVertical: 10, borderRadius: radius.md, alignItems: "center" },
  ctaButtonText: { color: colors.onPrimary, fontWeight: "700", fontSize: 14 },
  disclaimer: { fontSize: 11, color: colors.textMuted, marginTop: spacing.sm, lineHeight: 16 },
});
