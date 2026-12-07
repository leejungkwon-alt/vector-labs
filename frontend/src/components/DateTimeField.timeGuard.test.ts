// frontend/src/components/DateTimeField.timeGuard.test.ts
//
// 시/분 미선택 저장 차단 검증 + 시간 시트 "확인" 규칙.
//  - 시간 필드(웹)는 날짜처럼 "한 칸 필드 + 바닥 시트"이고, 시트 확인은 시·분이 **둘 다** 선택됐을 때만 확정된다.
//  - guardTimeSelection: "시간을 몰라요"(unknownTime)가 켜져 있으면 검증을 건너뛴다(noon+null 저장 유지).
//  - 완료 여부를 넘기지 않은 사용처(undefined)는 기존 동작을 유지한다.
import { applyTimeSheetConfirm, guardTimeSelection, isTimeFieldConfirmedText, parseTimeSheetValue } from "./DateTimeField";

const msg = "시와 분을 모두 골라 주세요.";

describe("guardTimeSelection — birth-input / compatibility 저장 직전 검증", () => {
  it("시간을 몰라요가 꺼져 있고 시·분 미선택이면 차단", () => {
    expect(guardTimeSelection(false, false, msg)).toBe(false);
  });

  it("시·분을 모두 고르면 통과", () => {
    expect(guardTimeSelection(true, false, msg)).toBe(true);
  });

  it("시간을 몰라요(unknownTime=true)면 미선택이어도 통과 (noon + null 저장 유지)", () => {
    expect(guardTimeSelection(false, true, msg)).toBe(true);
    expect(guardTimeSelection(true, true, msg)).toBe(true);
  });

  it("완료 여부를 넘기지 않은 사용처(구버전 화면)는 기존처럼 통과", () => {
    expect(guardTimeSelection(undefined, false, msg)).toBe(true);
  });
});

describe("parseTimeSheetValue — 시간 시트 확인 규칙(둘 다 선택해야 확정)", () => {
  it("시·분이 둘 다 선택되면 확정값을 돌려준다", () => {
    expect(parseTimeSheetValue(9, 45)).toEqual({ hour: 9, minute: 45 });
    expect(parseTimeSheetValue(0, 0)).toEqual({ hour: 0, minute: 0 });
    expect(parseTimeSheetValue(23, 59)).toEqual({ hour: 23, minute: 59 });
  });

  it("시만/분만 선택되면 확정하지 않는다(시트 유지 + 안내)", () => {
    expect(parseTimeSheetValue(9, null)).toBeNull();
    expect(parseTimeSheetValue(null, 45)).toBeNull();
    expect(parseTimeSheetValue(null, null)).toBeNull();
  });

  it("범위를 벗어난 값은 확정하지 않는다", () => {
    expect(parseTimeSheetValue(24, 0)).toBeNull();
    expect(parseTimeSheetValue(-1, 0)).toBeNull();
    expect(parseTimeSheetValue(0, 60)).toBeNull();
    expect(parseTimeSheetValue(1.5, 30)).toBeNull();
  });
});

describe("applyTimeSheetConfirm — 확인 시 확정 상태를 함께 세팅", () => {
  it("12:00 확정: 화면 기본값과 같은 값이어도 confirmed=true (placeholder 로 되돌아가지 않음)", () => {
    const r = applyTimeSheetConfirm(12, 0);
    expect(r.confirmed).toBe(true);
    expect(r.keepOpen).toBe(false);
    expect(r.next?.getHours()).toBe(12);
    expect(r.next?.getMinutes()).toBe(0);
    // 확정 후 필드 표시는 값이지 placeholder 가 아니다.
    expect(isTimeFieldConfirmedText(r.confirmed, r.next as Date, "PLACEHOLDER")).toBe("12:00");
  });

  it("00:00 확정: confirmed=true 유지", () => {
    const r = applyTimeSheetConfirm(0, 0);
    expect(r.confirmed).toBe(true);
    expect(r.next?.getHours()).toBe(0);
    expect(r.next?.getMinutes()).toBe(0);
    expect(isTimeFieldConfirmedText(r.confirmed, r.next as Date, "PLACEHOLDER")).toBe("00:00");
  });

  it("09:45 확정: 기존 formatPickerTime 형식 표시", () => {
    const r = applyTimeSheetConfirm(9, 45);
    expect(isTimeFieldConfirmedText(r.confirmed, r.next as Date, "PLACEHOLDER")).toBe("09:45");
  });

  it("하나라도 비면 확정하지 않고 시트를 유지한다", () => {
    expect(applyTimeSheetConfirm(9, null)).toEqual({ confirmed: false, next: null, keepOpen: true });
    expect(applyTimeSheetConfirm(null, 45)).toEqual({ confirmed: false, next: null, keepOpen: true });
  });
});

describe("isTimeFieldConfirmedText — 필드 표시(프리필/취소)", () => {
  const PLACEHOLDER = "출생 시간을 선택해 주세요";

  it("취소(미확정)면 값이 있어도 placeholder 를 보여 준다(값을 바꾸지 않음)", () => {
    expect(isTimeFieldConfirmedText(false, new Date(2000, 0, 1, 9, 45), PLACEHOLDER)).toBe(PLACEHOLDER);
    expect(isTimeFieldConfirmedText(false, new Date(2000, 0, 1, 12, 0), PLACEHOLDER)).toBe(PLACEHOLDER);
  });

  it("프리필/확정이면 저장값을 그대로 보여 준다", () => {
    expect(isTimeFieldConfirmedText(true, new Date(2000, 0, 1, 9, 45), PLACEHOLDER)).toBe("09:45");
    expect(isTimeFieldConfirmedText(true, new Date(2000, 0, 1, 12, 0), PLACEHOLDER)).toBe("12:00");
    expect(isTimeFieldConfirmedText(true, new Date(2000, 0, 1, 0, 5), PLACEHOLDER)).toBe("00:05");
  });
});
