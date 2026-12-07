import { createElement, useEffect, useState } from "react";
import { Alert, Platform, Text, TouchableOpacity, View } from "react-native";
import type { StyleProp, TextStyle, ViewStyle } from "react-native";
import DateTimePicker, { DateTimePickerEvent } from "@react-native-community/datetimepicker";

// 👇 커스텀 휠 피커 추가
import BirthDateWheelPicker from "./BirthDateWheelPicker";
import { useT } from "@/i18n";

type Props = {
  mode: "date" | "time";
  value: Date;
  onChange: (next: Date) => void;
  displayText: string;
  disabled?: boolean;
  style?: StyleProp<ViewStyle>;
  textStyle?: StyleProp<TextStyle>;
  /** 시간(time) 입력에서 "시·분이 모두 선택됐는지"를 부모에 알려 준다(웹 select 전용). */
  onComplete?: (complete: boolean) => void;
};

const pad = (n: number, w = 2) => String(n).padStart(w, "0");
const dateStr = (d: Date) => `${pad(d.getFullYear(), 4)}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const timeStr = (d: Date) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;
const MIN_DATE = "1900-01-01";

// 웹 시(0~23)·분(0~59) 목록. "다음"을 누르기 전까지는 강제로 00:00 을 채우지 않는다.
const HOURS = Array.from({ length: 24 }, (_, i) => i);
const MINUTES = Array.from({ length: 60 }, (_, i) => i);

// 시간 입력의 "선택 완료" 상태
//  - 웹: 시/분 <select> 를 **둘 다 고른 뒤**에만 완료로 본다(선택 전은 미완료).
//  - 네이티브: DateTimePicker 로 실제 시각을 고르는 입력이므로 완료로 본다(여기서는 검증하지 않는다).
//  - 호출부(부모)가 onComplete 로 이 값을 받아 저장 직전 검증에 쓴다.

/** 사용자에게 짧은 안내를 띄운다(웹은 alert, 네이티브는 Alert). */
function notify(message: string) {
  if (Platform.OS === "web") alert(message);
  else Alert.alert(message);
}

/**
 * 저장/계산 직전 검증: "시간을 몰라요"가 꺼져 있는데 시·분이 모두 선택되지 않았으면
 * 사용자에게 안내하고 false 를 돌려준다(호출부는 진행을 중단).
 *  - unknownTime 이 true 면(시간 모름) 검증하지 않는다 → 기존 noon + null 저장 흐름 유지.
 *  - timeComplete 는 DateTimeField 의 onComplete 가 알려 준 값(웹 select 완료 여부).
 *  - timeComplete 를 넘기지 않은 호출부(구버전 사용처)는 기존 동작을 유지하도록 통과시킨다.
 */
export function guardTimeSelection(
  timeComplete: boolean | undefined,
  unknownTime: boolean,
  message: string,
): boolean {
  if (unknownTime) return true;
  if (timeComplete === undefined) return true;
  if (timeComplete) return true;
  notify(message);
  return false;
}

/**
 * 웹 시간 입력: 보이는 `시`/`분` <select> 두 개.
 * - 네이티브는 DateTimePicker 를 그대로 쓰고, 이 컴포넌트는 Platform.OS === "web" 에서만 쓰인다.
 * - 둘 중 하나만 고른 상태에서 호출부로 넘기지 않는다(onChange 는 둘 다 골랐을 때만 호출).
 */
function WebTimeField({
  value, onChange, displayText, disabled, style, textStyle, onComplete,
}: {
  value: Date;
  onChange: (next: Date) => void;
  displayText: string;
  disabled?: boolean;
  style?: StyleProp<ViewStyle>;
  textStyle?: StyleProp<TextStyle>;
  onComplete?: (complete: boolean) => void;
}) {
  const t = useT();
  const [hour, setHour] = useState<number | null>(null);
  const [minute, setMinute] = useState<number | null>(null);

  // 화면 상태(value)가 바깥에서 바뀌면(프로필 프리필 등) 표시값도 그대로 따라간다.
  // 마운트 시에는 부모 기본값(12:00)을 그대로 쓰지 않고 **빈 선택**으로 시작한다.
  useEffect(() => {
    setHour((prev) => (prev === null ? null : value.getHours()));
  }, [value]);
  useEffect(() => {
    setMinute((prev) => (prev === null ? null : value.getMinutes()));
  }, [value]);

  // 둘 다 골랐을 때만 onChange. (시만/분만 고른 상태는 화면 상태를 바꾸지 않는다)
  useEffect(() => {
    if (hour === null || minute === null) return;
    if (hour === value.getHours() && minute === value.getMinutes()) return;
    onChange(new Date(value.getFullYear(), value.getMonth(), value.getDate(), hour, minute, 0, 0));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hour, minute]);

  // 시·분 선택 완료 여부를 부모에 알린다(저장 직전 검증용).
  const selectedComplete = hour !== null && minute !== null;
  useEffect(() => {
    onComplete?.(selectedComplete);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedComplete]);

  const incomplete = !disabled && !selectedComplete;

  const selectStyle: any = {
    flex: 1,
    minWidth: 0,
    height: 24,
    border: 0,
    padding: "0 4px",
    margin: 0,
    fontSize: 15,
    color: "inherit",
    backgroundColor: "transparent",
    cursor: disabled ? "default" : "pointer",
    appearance: "none",
    WebkitAppearance: "none",
    MozAppearance: "none",
    textAlign: "center",
  };

  return (
    <View style={[style, disabled && { opacity: 0.4 }]}>
      {/* 스크린리더용: 표시 문구 전체를 읽어 준다. */}
      <Text style={textStyle} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
        {displayText}
      </Text>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 4, marginTop: 2 }}>
        <View style={{ flexDirection: "row", alignItems: "center", flex: 1 }}>
          <View style={{ flex: 1 }}>
            {createElement(
              "select",
              {
                value: hour === null ? "" : String(hour),
                disabled,
                "aria-label": t("datePicker.hour"),
                onChange: (e: any) => {
                  const v = String(e?.target?.value ?? "");
                  setHour(v === "" ? null : Number(v));
                },
                style: selectStyle,
              },
              [
                createElement("option", { key: "empty", value: "" }, t("datePicker.hourPlaceholder")),
                ...HOURS.map((h) =>
                  createElement("option", { key: h, value: String(h) }, pad(h)),
                ),
              ],
            )}
          </View>
          <Text style={{ fontSize: 15, marginLeft: 2 }}>{t("datePicker.hourUnit")}</Text>
        </View>
        <View style={{ flexDirection: "row", alignItems: "center", flex: 1 }}>
          <View style={{ flex: 1 }}>
            {createElement(
              "select",
              {
                value: minute === null ? "" : String(minute),
                disabled,
                "aria-label": t("datePicker.minute"),
                onChange: (e: any) => {
                  const v = String(e?.target?.value ?? "");
                  setMinute(v === "" ? null : Number(v));
                },
                style: selectStyle,
              },
              [
                createElement("option", { key: "empty", value: "" }, t("datePicker.minutePlaceholder")),
                ...MINUTES.map((m) =>
                  createElement("option", { key: m, value: String(m) }, pad(m)),
                ),
              ],
            )}
          </View>
          <Text style={{ fontSize: 15, marginLeft: 2 }}>{t("datePicker.minuteUnit")}</Text>
        </View>
      </View>
      {disabled && (
        <Text style={[textStyle, { fontSize: 13, opacity: 0.8 }]}>{displayText}</Text>
      )}
      {incomplete && (
        <Text style={{ fontSize: 12, marginTop: 4, opacity: 0.8 }}>{t("datePicker.timeIncomplete")}</Text>
      )}
    </View>
  );
}

export function DateTimeField({ mode, value, onChange, displayText, disabled, style, textStyle, onComplete }: Props) {
  const [showNative, setShowNative] = useState(false);
  const [showWheel, setShowWheel] = useState(false);

  // =========================================================
  // 1. 날짜(mode="date") 선택: 웹/앱 상관없이 무조건 휠 피커 사용!
  // =========================================================
  if (mode === "date") {
    return (
      <>
        <TouchableOpacity
          style={[style, disabled && { opacity: 0.4 }]}
          disabled={disabled}
          onPress={() => {
            if (Platform.OS === "web") {
              // 텔레그램 웹뷰 터치 씹힘 방지: 포커스 해제 후 약간의 지연
              if (typeof document !== "undefined" && document.activeElement instanceof HTMLElement) {
                document.activeElement.blur();
              }
              setTimeout(() => setShowWheel(true), 50);
            } else {
              setShowWheel(true);
            }
          }}
        >
          <Text style={textStyle}>{displayText}</Text>
        </TouchableOpacity>

        {showWheel && (
          <BirthDateWheelPicker
            visible={showWheel}
            initialDate={dateStr(value)}
            onClose={() => setShowWheel(false)}
            onConfirm={(dateString) => {
              const [y, m, d] = dateString.split("-").map(Number);
              onChange(new Date(y, m - 1, d));
            }}
          />
        )}
      </>
    );
  }

  // =========================================================
  // 2. 시간(mode="time") 선택
  //    - 웹: 보이는 시/분 <select> 두 개 (투명 overlay input 제거)
  //    - 네이티브: 기존 DateTimePicker 스피너 유지
  // =========================================================
  if (Platform.OS === "web") {
    return (
      <WebTimeField
        value={value}
        onChange={onChange}
        displayText={displayText}
        disabled={disabled}
        style={style}
        textStyle={textStyle}
        onComplete={onComplete}
      />
    );
  }

  return (
    <>
      <TouchableOpacity
        style={[style, disabled && { opacity: 0.4 }]}
        disabled={disabled}
        onPress={() => setShowNative(true)}
      >
        <Text style={textStyle}>{displayText}</Text>
      </TouchableOpacity>
      {showNative && (
        <DateTimePicker
          value={value}
          mode="time"
          display="spinner"
          onChange={(event: DateTimePickerEvent, d?: Date) => {
            setShowNative(false);
            if (event.type === "set" && d) onChange(d);
          }}
        />
      )}
    </>
  );
}