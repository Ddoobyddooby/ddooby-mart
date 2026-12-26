import { expect, it } from "vitest";

import { callAdminApi } from "./api";
import { call } from "./collections-client";
import { mapReviewFailure } from "./review";
import { qrSource, readAppName, readCode, spacedSecret, unfinishedIds, verifiedApps } from "./mfa";

const factor = (id: string, status: string, created_at: string, friendly_name?: string, factor_type = "totp") => ({ id, status, created_at, friendly_name, factor_type });

it("등록을 마친 앱과 하다 만 등록을 나눈다", () => {
  const factors = [factor("b", "verified", "2026-12-02T00:00:00Z", "예비"), factor("a", "verified", "2026-12-01T00:00:00Z"), factor("c", "unverified", "2026-12-03T00:00:00Z", "만듦"), factor("p", "verified", "2026-12-01T00:00:00Z", "전화", "phone")];
  expect(verifiedApps(factors).map(({ id, name }) => [id, name])).toEqual([["a", "이름 없는 앱"], ["b", "예비"]]);
  expect(unfinishedIds(factors)).toEqual(["c"]);
});

it("숫자 6자리만 받는다", () => {
  expect(["123456", "123 456", " １２３４５６ "].map(readCode)).toEqual(["123456", "123456", "123456"]);
  expect(["12345", "1234567", "12a456", "", null].map(readCode)).toEqual([null, null, null, null, null]);
});

it("앱 이름은 1~30자", () => {
  expect(readAppName("  내 휴대폰 ")).toBe("내 휴대폰");
  expect(["", "  ", "가".repeat(31), null].map(readAppName)).toEqual([null, null, null, null]);
});

it("QR의 #이 주소를 자르지 않게 인코딩하고, 키는 네 글자씩 띄운다", () => {
  const src = qrSource('data:image/svg+xml;utf-8,<svg fill="#000"/>');
  expect(src).not.toContain("#");
  expect(decodeURIComponent(src.split(",")[1]!)).toBe('<svg fill="#000"/>');
  expect(spacedSecret("ABCDEFGHIJ")).toBe("ABCD EFGH IJ");
});

it("MFA_REQUIRED는 권한 없음이 아니라 로그인 필요로 다룬다(서버·브라우저 호출 모두)", async () => {
  const respond = (code: string) => async () => Response.json({ error: { code, message: "x", details: [], request_id: "r" } }, { status: 403 });
  const server = (code: string) => callAdminApi({ method: "GET", path: "/api/v1/admin/regions" }, { apiBaseUrl: new URL("http://127.0.0.1:8000"), getToken: async () => "t", fetchImpl: respond(code) });
  const browser = (code: string) => call(respond(code), "GET", "", (data) => data);
  for (const send of [server, browser]) {
    expect(await send("MFA_REQUIRED")).toMatchObject({ ok: false, status: 401, error: { code: "MFA_REQUIRED" } });
    expect(await send("FORBIDDEN")).toMatchObject({ ok: false, status: 403 });
  }
  const failed = await server("MFA_REQUIRED");
  if (!failed.ok) expect(mapReviewFailure(failed).reload).toBe("login");
});
