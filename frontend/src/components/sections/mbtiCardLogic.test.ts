// frontend/src/components/sections/mbtiCardLogic.test.ts
// 4축 카드 관련 순수 로직 검증(렌더 라이브러리 미설치 환경 대응).
// ⚠️ 이 테스트는 화면 렌더가 아니라 props → 표시 정보 변환 규칙을 검증한다.
import { axisDisplay } from "./MbtiContrastCard";

describe("axisDisplay (4축 대조 축 표시)", () => {
  it("ei/sn/tf/jp 축 이름을 번역 키로 매핑한다", () => {
    expect(axisDisplay({ axis: "ei", user_letter: "E", status: "match" }).nameKey)
      .toBe("mbtiContrast.axisEi");
    expect(axisDisplay({ axis: "sn", user_letter: "S", status: "open" }).nameKey)
      .toBe("mbtiContrast.axisSn");
    expect(axisDisplay({ axis: "tf", user_letter: "F", status: "differ" }).nameKey)
      .toBe("mbtiContrast.axisTf");
    expect(axisDisplay({ axis: "jp", user_letter: "J", status: "match" }).nameKey)
      .toBe("mbtiContrast.axisJp");
  });

  it("status(match/differ/open)를 텍스트 라벨 키로 매핑한다", () => {
    expect(axisDisplay({ axis: "ei", user_letter: "E", status: "match" }).statusKey)
      .toBe("mbtiContrast.axesMatch");
    expect(axisDisplay({ axis: "ei", user_letter: "I", status: "differ" }).statusKey)
      .toBe("mbtiContrast.axesDiffer");
    expect(axisDisplay({ axis: "ei", user_letter: "E", status: "open" }).statusKey)
      .toBe("mbtiContrast.axesOpen");
  });

  it("알 수 없는 축/상태는 원본 값을 그대로 돌려준다(예외 없음)", () => {
    const shown = axisDisplay({ axis: "zz", user_letter: "X", status: "weird" });
    expect(shown.nameKey).toBe("zz");
    expect(shown.statusKey).toBe("weird");
    expect(shown.userLetter).toBe("X");
  });

  it("user_letter 가 비어 있어도 문자열로 안전 변환한다", () => {
    const shown = axisDisplay({
      axis: "ei",
      user_letter: undefined as unknown as string,
      status: "match",
    });
    expect(shown.userLetter).toBe("");
  });
});
