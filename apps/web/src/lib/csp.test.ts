import { describe, expect, it } from "vitest";

import { buildAdminCsp, buildConsumerCsp, newNonce } from "./csp";

function directives(csp: string): Record<string, string[]> {
  return Object.fromEntries(csp.split("; ").map((part) => {
    const [name, ...values] = part.split(" ");
    return [name!, values];
  }));
}

describe("buildAdminCsp", () => {
  it("connect-src는 같은 출처 + Supabase 출처 하나(경로 없이, 와일드카드 없음)", () => {
    const csp = directives(buildAdminCsp({ nonce: "abc", supabaseUrl: "http://127.0.0.1:54321/", dev: false }));
    expect(csp["connect-src"]).toEqual(["'self'", "http://127.0.0.1:54321"]);
    expect(Object.values(csp).flat().some((value) => value.includes("*"))).toBe(false);
  });

  it("Supabase URL이 없거나 이상하면 같은 출처만", () => {
    expect(directives(buildAdminCsp({ nonce: "a", supabaseUrl: undefined, dev: false }))["connect-src"]).toEqual(["'self'"]);
    expect(directives(buildAdminCsp({ nonce: "a", supabaseUrl: "javascript:alert(1)", dev: false }))["connect-src"]).toEqual(["'self'"]);
  });

  it("nonce·strict-dynamic, 운영에는 unsafe-eval 없음", () => {
    const prod = directives(buildAdminCsp({ nonce: "n1", supabaseUrl: null, dev: false }));
    expect(prod["script-src"]).toEqual(["'self'", "'nonce-n1'", "'strict-dynamic'"]);
    expect(directives(buildAdminCsp({ nonce: "n1", supabaseUrl: null, dev: true }))["script-src"]).toContain("'unsafe-eval'");
    expect(prod["frame-ancestors"]).toEqual(["'none'"]);
    expect(prod["object-src"]).toEqual(["'none'"]);
    expect(prod["img-src"]).toEqual(["'self'", "blob:", "data:"]);
  });

  it("nonce는 요청마다 다르다", () => {
    expect(newNonce()).not.toBe(newNonce());
    expect(newNonce()).toMatch(/^[A-Za-z0-9+/]{22}==$/);
  });
});

describe("buildConsumerCsp", () => {
  it("같은 출처만 허용하고 나머지는 관리자와 같다", () => {
    const consumer = directives(buildConsumerCsp({ nonce: "n1", dev: false }));
    expect(consumer["connect-src"]).toEqual(["'self'"]);
    expect(consumer["img-src"]).toEqual(["'self'", "data:"]);
    const admin = directives(buildAdminCsp({ nonce: "n1", supabaseUrl: null, dev: false }));
    expect({ ...consumer, "img-src": [], "script-src": [] }).toEqual({ ...admin, "img-src": [], "script-src": [] });
  });

  it("wasm만 더 허용하고 unsafe-eval은 운영에 없다. 관리자에는 wasm도 없다", () => {
    const script = (csp: string) => directives(csp)["script-src"];
    expect(script(buildConsumerCsp({ nonce: "n1", dev: false }))).toEqual(["'self'", "'nonce-n1'", "'strict-dynamic'", "'wasm-unsafe-eval'"]);
    expect(script(buildAdminCsp({ nonce: "n1", supabaseUrl: null, dev: true }))).not.toContain("'wasm-unsafe-eval'");
  });
});
