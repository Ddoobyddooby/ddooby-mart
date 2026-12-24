import { describe, expect, it, vi } from "vitest";

import { fetchProduct, toRecent } from "./product";

const ID = "0b5b1f0e-1111-4222-8333-444455556666";
const milk = { id: ID, name: "우유", brand: "초록", origin: "국산", category_code: "milk", quantity: "1", quantity_unit: "L", pack_count: 1, barcodes: [] };
const read = (response: Response | Error, id = ID) => {
  const fetcher = vi.fn<typeof fetch>(async () => {
    if (response instanceof Error) throw response;
    return response;
  });
  return { result: fetchProduct(id, { baseUrl: new URL("http://api.test"), fetcher }), fetcher };
};

describe("상품 읽기", () => {
  it("필요한 정보만 담고 최근 조회 모양으로 바꾼다", async () => {
    const result = await read(Response.json(milk)).result;
    if (result.kind !== "ok") throw new Error(result.kind);
    expect(result.product).not.toHaveProperty("barcodes");
    expect(toRecent(result.product)).toEqual({ product_id: ID, name: "우유", spec: "초록 · 국산 · 1L", category_code: "milk" });
  });
  it("규격 없는 상품과 규격을 읽을 수 없는 응답을 구분한다", async () => {
    expect(await read(Response.json({ ...milk, quantity: null, quantity_unit: null })).result).toMatchObject({ kind: "ok", product: { quantity: null } });
    expect(await read(Response.json({ ...milk, quantity: "0" })).result).toEqual({ kind: "error" });
  });
  it("기준 단위를 읽을 수 없으면 상품은 보여 주되 기준은 없다고 한다", async () => {
    expect(await read(Response.json({ ...milk, base_quantity: "100", base_unit: "mL" })).result).toMatchObject({ product: { basis: { base_quantity: "100", base_unit: "mL" } } });
    for (const broken of [{}, { base_quantity: "0", base_unit: "mL" }, { base_quantity: "100", base_unit: "net" }]) {
      expect(await read(Response.json({ ...milk, ...broken })).result).toMatchObject({ kind: "ok", product: { basis: null } });
    }
  });
  it("없는 상품과 장애를 구분한다", async () => {
    expect(await read(new Response(null, { status: 404 })).result).toEqual({ kind: "missing" });
    expect(await read(new Response(null, { status: 503 })).result).toEqual({ kind: "error" });
    expect(await read(new Error("끊김")).result).toEqual({ kind: "error" });
  });
  it("상품 주소가 아니면 묻지 않는다", async () => {
    const { result, fetcher } = read(Response.json(milk), "..%2Fadmin");
    expect(await result).toEqual({ kind: "missing" });
    expect(fetcher).not.toHaveBeenCalled();
  });
});
