import { createElement, useEffect, useState } from "react";
import { Alert, Platform, Text, TouchableOpacity, View } from "react-native";
import type { StyleProp, TextStyle, ViewStyle } from "react-native";
import DateTimePicker, { DateTimePickerEvent } from "@react-native-community/datetimepicker";

// 👇 커스텀 휠 피커 추가
import BirthDateWheelPicker from "./BirthDateWheelPicker";
import BirthTimeSheet from "./BirthTimeSheet";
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
  /**
   * 저장된 birth_time("HH:MM[:SS]"). 넘어오면 **처음부터 확정된 값**으로 표시한다(프로필 프리필).
   *  값 비교로 프리필을 추론하지 않기 위해 명시적으로 받는다(null/undefined = 미확정).
   */
  prefillHint?: string | null;
};

const pad = (n: number, w = 2) => String(n).padStart(w, "0");
const dateStr = (d: Date) => `${pad(d.getFullYear(), 4)}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const timeStr = (d: Date) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;
const MIN_DATE = "1900-01-01";

// 웹 시(0~23)·분(0~59) 목록. "다음"을 누르기 전에는 강제로 00:00 을 채우지 않는다.
const HOURS = Array.from({ length: 24 }, (_, i) => i);
const MINUTES = Array.from({ length: 60 }, (_, i) => i);

/**
 * 시트 "확인" 규칙(순수 함수): 시·분이 **둘 다** 선택됐을 때만 확정값을 돌려준다.
 * 하나라도 비었으면 null → 시트는 닫히지 않고 datePicker.timeIncomplete 안내를 보여 준다.
 */
export function parseTimeSheetValue(
  hour: number | null,
  minute: number | null,
): { hour: number; minute: number } | null {
  if (hour === null || minute === null) return null;
  if (!Number.isInteger(hour) || !Number.isInteger(minute)) return null;
  if (hour < 0 || hour > 23 || minute < 0 || minute > 59) return null;
  return { hour, minute };
}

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
 * 시트 "확인" 시점의 상태 변화(순수 함수). React 상태에 의존하지 않고 규칙만 검증할 수 있게 분리한다.
 *  - 둘 다 선택됨: 값 확정(confirmed=true) + onChange(Date) + 시트 닫힘
 *  - 하나라도 빔: 확정하지 않고 시트 유지 + timeIncomplete 안내
 */
export function applyTimeSheetConfirm(
  hour: number | null,
  minute: number | null,
): { confirmed: boolean; next: Date | null; keepOpen: boolean } {
  const value = parseTimeSheetValue(hour, minute);
  if (!value) return { confirmed: false, next: null, keepOpen: true };
  return { confirmed: true, next: new Date(2000, 0, 1, value.hour, value.minute), keepOpen: false };
}

/** 필드 표시 문구: 확정이면 "HH:MM", 미확정이면 안내 문구(placeholder). */
export function isTimeFieldConfirmedText(confirmed: boolean, value: Date, placeholder: string): string {
  return confirmed ? `${pad(value.getHours())}:${pad(value.getMinutes())}` : placeholder;
}

/**
 * 웹 시간 입력: 날짜(date) 분기와 같은 "한 칸 필드 + 바닥 시트" 방식.
 * - 필드: 아직 확정하지 않았으면 안내 문구, 확정(프리필/시트 확인)이면 "HH:MM" 표시.
 * - 확정 상태는 **값 비교로 추론하지 않는다**. 시트 "확인"에서 onChange 를 부를 때 confirmed=true 로 세팅한다.
 *   (12:00 을 직접 확정해도 placeholder 로 되돌아가지 않는다)
 * - 초기 프리필(birth_time 이 있는 프로필)은 "확정"으로 시작한다.
 */
const HOUR_MINUTE_RE = /^\d{1,2}:\d{1,2}/;

function WebTimeField({
  value, onChange, disabled, style, textStyle, onComplete, prefillHint,
}: {
  value: Date;
  onChange: (next: Date) => void;
  disabled?: boolean;
  style?: StyleProp<ViewStyle>;
  textStyle?: StyleProp<TextStyle>;
  onComplete?: (complete: boolean) => void;
  prefillHint?: string | null;
}) {
  const t = useT();
  const [showSheet, setShowSheet] = useState(false);
  // 초기값(birth_time 프리필)만 확정으로 취급한다. 앱 화면 기본값 Date 는 "미확정".
  const [confirmed, setConfirmed] = useState<boolean>(() => HOUR_MINUTE_RE.test(prefillHint ?? ""));

  // 확정 상태를 부모에 알린다(미확정이면 저장 직전 검증에서 차단).
  useEffect(() => {
    onComplete?.(confirmed);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [confirmed]);

  const fieldText = isTimeFieldConfirmedText(confirmed, value, t("datePicker.timePlaceholder"));

  return (
    <>
      <TouchableOpacity
        style={[style, disabled && { opacity: 0.4 }]}
        disabled={disabled}
        onPress={() => {
          if (Platform.OS === "web") {
            // 텔레그램 웹뷰 터치 씹힘 방지: 포커스 해제 후 약간의 지연(날짜 분기와 동일)
            if (typeof document !== "undefined" && document.activeElement instanceof HTMLElement) {
              document.activeElement.blur();
            }
            setTimeout(() => setShowSheet(true), 50);
          } else {
            setShowSheet(true);
          }
        }}
      >
        <Text style={[textStyle, !confirmed && !disabled && { opacity: 0.5 }]}>{fieldText}</Text>
      </TouchableOpacity>

      {showSheet && (
        <BirthTimeSheet
          visible={showSheet}
          selected={{ hour: value.getHours(), minute: value.getMinutes() }}
          onClose={() => setShowSheet(false)}
          onConfirm={(h, m) => {
            // 확인 시점에 확정 상태를 함께 세팅한다(값 비교로 추론하지 않음).
            setConfirmed(true);
            onChange(new Date(2000, 0, 1, h, m));
          }}
        />
      )}
    </>
  );
}

export function DateTimeField({ mode, value, onChange, displayText, disabled, style, textStyle, onComplete, prefillHint }: Props) {
  const [showNative, setShowNative] = useState(false);
  const [showWheel, setShowWheel] = useState(false);
  const t = useT();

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
  //    - 웹: 날짜 분기와 같은 "한 칸 필드 + 바닥 시트(BirthTimeSheet)" 방식
  //    - 네이티브: 기존 DateTimePicker 스피너 유지
  // =========================================================
  if (Platform.OS === "web") {
    // "시간을 몰라요" 스위치가 켜지면 필드를 비활성화하고 기존 안내 문구를 그대로 보여 준다.
    if (disabled) {
      return (
        <TouchableOpacity style={[style, { opacity: 0.4 }]} disabled>
          <Text style={textStyle}>{displayText || t("birthInput.timeUnknown")}</Text>
        </TouchableOpacity>
      );
    }
    return (
      <WebTimeField
        value={value}
        onChange={onChange}
        style={style}
        textStyle={textStyle}
        onComplete={onComplete}
        prefillHint={prefillHint}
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