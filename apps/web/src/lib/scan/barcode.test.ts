import { describe, expect, it } from "vitest";

import { codeFromInput, codeFromScan, createConfirm, expandUpcE, hasValidCheckDigit } from "./barcode";

describe("hasValidCheckDigit", () => {
  it("8·12·13·14자리의 체크 숫자를 본다", () => {
    for (const code of ["96385074", "036000291452", "8801043014809", "18801043014806"]) expect(hasValidCheckDigit(code)).toBe(true);
    for (const code of ["96385075", "036000291453", "8801043014808", "", "880104301480", "88010430148", "880104301480a"]) {
      expect(hasValidCheckDigit(code)).toBe(false);
    }
  });
});

describe("expandUpcE", () => {
  it("끝 숫자 0~9의 규칙대로 펼친다", () => {
    expect(expandUpcE("04252614")).toBe("042100005264"); // 1
    expect(expandUpcE("01234532")).toBeNull(); // 체크 숫자가 다르다
    expect(expandUpcE("01234565")).toBe("012345000065"); // 6
    const withCheck = (seven: string) => [..."0123456789"].map((d) => expandUpcE(seven + d)).filter(Boolean);
    expect(withCheck("0123453")).toEqual([expect.stringMatching(/^01230000045\d$/)]);
    expect(withCheck("0123454")).toEqual([expect.stringMatching(/^01234000005\d$/)]);
    expect(withCheck("0123450")).toEqual([expect.stringMatching(/^01200000345\d$/)]);
    expect(withCheck("0123459")).toEqual([expect.stringMatching(/^01234500009\d$/)]);
  });

  // 기대값은 GS1 규칙으로 손으로 구했다. d1~d6 = 1·2·3·4·5·끝자리, 체크 숫자는 펼친 UPC-A 11자리로 계산한다.
  // 끝자리 2: 0 d1 d2 2 0000 d3 d4 d5 / 5~9: 0 d1~d5 0000 끝자리
  it.each([
    ["01234523", "012200003453"],
    ["01234558", "012345000058"],
    ["01234572", "012345000072"],
    ["01234589", "012345000089"],
  ])("%s → %s", (upcE, upcA) => expect(expandUpcE(upcE)).toBe(upcA));

  it("첫 자리가 0·1이 아니면 UPC-E가 아니다", () => expect(expandUpcE("96385074")).toBeNull());
});

describe("codeFromScan", () => {
  it("UPC-A는 12자리로 맞추고 EAN은 그대로 둔다", () => {
    expect(codeFromScan({ format: "EAN13", text: "8801043014809" })).toBe("8801043014809");
    expect(codeFromScan({ format: "EAN8", text: "96385074" })).toBe("96385074");
    expect(codeFromScan({ format: "EAN13", text: "0036000291452" })).toBe("036000291452");
  });

  it("UPC-E는 펼친 값이든 8자리든 UPC-A로 조회한다", () => {
    expect(codeFromScan({ format: "UPCE", text: "0042100005264" })).toBe("042100005264");
    expect(codeFromScan({ format: "UPCE", text: "04252614" })).toBe("042100005264");
    // EAN-8로는 맞는 숫자여도 UPC-E로 틀리면 버린다
    expect(codeFromScan({ format: "UPCE", text: "96385074" })).toBeNull();
  });

  it("체크 숫자가 틀리면 버린다", () => expect(codeFromScan({ format: "EAN13", text: "8801043014808" })).toBeNull());
});

describe("codeFromInput", () => {
  it("공백·하이픈을 지운다", () => {
    expect(codeFromInput(" 8-801043 014809 ")).toBe("8801043014809");
    expect(codeFromInput("9638-5074")).toBe("96385074");
  });

  it("0으로 시작하는 8자리는 UPC-E로 읽는다", () => expect(codeFromInput("04252614")).toBe("042100005264"));

  it("비었거나 글자가 섞였거나 자릿수·체크 숫자가 틀리면 null", () => {
    for (const value of ["", "  ", "우유", "8801043014808", "12345", "８８０１０４３０１４８０９"]) expect(codeFromInput(value)).toBeNull();
  });
});

describe("createConfirm", () => {
  it("같은 값이 연속 2번이면 받아들인다. 다른 값이 끼면 다시 센다", () => {
    const confirm = createConfirm();
    expect(["a", "b", "a", null, "a"].map(confirm)).toEqual([null, null, null, null, "a"]);
  });
});
