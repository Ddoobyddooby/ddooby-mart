import { describe, expect, it, vi } from "vitest";

import { lookupBarcode, lookupText } from "./lookup";

const signal = () => new AbortController().signal;
const answer = (status: number, body: unknown) => vi.fn(async () => Response.json(body, { status })) as unknown as typeof fetch;
const fault = (code: string, type?: string) => ({ error: { code, message: "", details: type ? [{ loc: ["path", "code"], type }] : [] } });
const look = (fetcher: typeof fetch) => lookupBarcode("8801043014809", signal(), { fetcher });

describe("lookupBarcode", () => {
  it("상품이면 id를 준다", async () => {
    const fetcher = answer(200, { id: "p1", name: "라면" });
    expect(await look(fetcher)).toEqual({ kind: "found", productId: "p1" });
    expect(vi.mocked(fetcher).mock.calls[0]![0]).toBe("/api/v1/products/barcode/8801043014809");
    expect(vi.mocked(fetcher).mock.calls[0]![1]).toMatchObject({ credentials: "omit" });
  });

  it("미등록·매장 내·번호 오류를 가른다", async () => {
    expect(await look(answer(404, fault("NOT_FOUND")))).toEqual({ kind: "missing" });
    expect(await look(answer(422, fault("VALIDATION_ERROR", "restricted_barcode")))).toEqual({ kind: "restricted" });
    expect(await look(answer(422, fault("VALIDATION_ERROR", "invalid_check_digit")))).toEqual({ kind: "invalid" });
    expect(await look(answer(422, fault("VALIDATION_ERROR", "value_error")))).toEqual({ kind: "invalid" });
  });

  it("그 밖은 미등록이 아니라 확인 실패다", async () => {
    const failures = [
      answer(503, fault("SERVICE_UNAVAILABLE")),
      answer(404, { detail: "Not Found" }),
      answer(200, { name: "id 없음" }),
      vi.fn(async () => new Response("<html>", { status: 502 })) as unknown as typeof fetch,
      vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))) as unknown as typeof fetch,
    ];
    for (const fetcher of failures) expect(await look(fetcher)).toEqual({ kind: "error" });
  });

  it("응답이 오지 않으면 시간이 지나 실패로 끝내고, 취소하면 요청도 끊는다", async () => {
    const hang = ((_: string, init: RequestInit) =>
      new Promise((_resolve, reject) => init.signal!.addEventListener("abort", () => reject(new Error("aborted"))))) as unknown as typeof fetch;
    expect(await lookupBarcode("1", signal(), { fetcher: hang, timeoutMs: 5 })).toEqual({ kind: "error" });
    const leaving = new AbortController();
    const pending = lookupBarcode("1", leaving.signal, { fetcher: hang });
    leaving.abort();
    expect(await pending).toEqual({ kind: "error" });
  });
});

describe("lookupText", () => {
  it("검색 화면과 같은 문구를 쓰고 통신 오류는 따로 말한다", () => {
    expect(lookupText("missing").title).toBe("아직 등록되지 않은 바코드예요");
    expect(lookupText("restricted").title).toBe("매장 안에서만 쓰는 바코드예요");
    expect(lookupText("invalid").title).toBe("바코드 번호가 맞지 않아요");
    expect(lookupText("error").title).toBe("상품을 확인하지 못했어요");
  });
});
