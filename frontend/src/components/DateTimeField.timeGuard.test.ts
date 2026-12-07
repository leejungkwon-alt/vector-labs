// frontend/src/components/DateTimeField.timeGuard.test.ts
//
// 시/분 미선택 저장 차단 검증.
//  - 웹 시/분 <select> 는 둘 다 고르기 전 부모 onChange 를 호출하지 않고,
//    DateTimeField 는 onComplete 로 "시·분 선택 완료" 여부를 부모에 알려 준다.
//  - guardTimeSelection: "시간을 몰라요"(unknownTime)가 켜져 있으면 검증을 건너뛴다(noon+null 저장 유지).
//  - 완료 여부를 넘기지 않은 사용처(undefined)는 기존 동작을 유지한다.
import { guardTimeSelection } from "./DateTimeField";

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
