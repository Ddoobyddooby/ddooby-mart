import { describe, expect, it } from "vitest";

import { adminLoginHref, safeAdminNext } from "./redirect";

describe("safeAdminNext", () => {
  it.each([
    ["/admin", "/admin"],
    ["/admin/stores", "/admin/stores"],
    ["/admin/reviews/123?tab=open", "/admin/reviews/123?tab=open"],
    ["/admin?x=1#top", "/admin?x=1#top"],
  ])("내부 관리자 경로 %s 허용", (input, expected) => {
    expect(safeAdminNext(input)).toBe(expected);
  });

  it.each([
    undefined,
    null,
    42,
    ["/admin/stores"],
    "",
    "admin",
    "https://evil.example/admin",
    "//evil.example/admin",
    "/\\evil.example",
    "\\\\evil.example",
    "/admin//evil.example",
    "/%2F%2Fevil.example",
    "/admin/%2e%2e/",
    "/admin/../search",
    "/admin/./stores",
    "/admin/%5c",
    "/administrator",
    "/search?next=/admin",
    "/",
    "/admin/login",
    "/admin/login?next=/admin",
    "/admin/login/",
    "/admin\u0000",
    "/admin\t/x",
    "/admin /x",
    "javascript:alert(1)",
    `/admin/${"a".repeat(600)}`,
  ])("거부해 /admin으로: %j", (input) => {
    expect(safeAdminNext(input)).toBe("/admin");
  });
});

describe("adminLoginHref", () => {
  it("기본 경로면 next 생략", () => {
    expect(adminLoginHref("/admin")).toBe("/admin/login");
    expect(adminLoginHref("https://evil.example")).toBe("/admin/login");
  });
  it("내부 경로는 인코딩해 붙인다", () => {
    expect(adminLoginHref("/admin/stores?x=1")).toBe("/admin/login?next=%2Fadmin%2Fstores%3Fx%3D1");
  });
});
