/** 상품 한 개의 이름·규격(GET /products/{id}). 서버 컴포넌트에서만 부른다. 가격은 product-prices.ts·price-check.ts가 브라우저에서 읽는다. */
import type { Schema } from "@ddooby-mart/api-client";

import { productText } from "@/lib/consumer/offer-text";
import type { RecentProduct } from "@/lib/consumer/recent";
import { hasSpec, isKeyOf, isObj, isPositive, isText, isTextOrNull } from "@/lib/consumer/response-check";
import { getApiBaseUrl } from "@/lib/env";

export type Product = Pick<
  Schema<"ProductPublic">,
  "id" | "name" | "brand" | "origin" | "category_code" | "quantity" | "quantity_unit" | "pack_count"
> & {
  /** 단위가격의 기준. 규격 없는 상품의 가격 체크에만 쓴다. 읽을 수 없으면 null */
  basis: Pick<Schema<"ProductPublic">, "base_quantity" | "base_unit"> | null;
};
/** missing: 없거나 비활성이거나 상품 주소가 아님. error: 있는지 모름 */
export type ProductResult = { kind: "ok"; product: Product } | { kind: "missing" } | { kind: "error" };

const TIMEOUT_MS = 5_000;
const BASE_UNITS: Record<Schema<"ProductPublic">["base_unit"], true> = { g: true, mL: true, ea: true };
const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

export function parseProduct(o: unknown): Product | null {
  if (!isObj(o) || !isText(o.id) || !isText(o.name) || !isText(o.category_code)) return null;
  const { id, name, category_code, brand, origin, quantity, quantity_unit, pack_count, base_quantity, base_unit } = o as Schema<"ProductPublic">;
  // 규격이 없는 상품과 규격을 읽을 수 없는 응답은 다르다. 뒤의 경우를 "중량별 판매"로 보이게 하지 않는다
  if (quantity !== null && !hasSpec(o)) return null;
  const spec = quantity === null ? { quantity: null, quantity_unit: null, pack_count: 1 } : { quantity, quantity_unit, pack_count };
  const basis = isPositive(base_quantity) && isKeyOf(BASE_UNITS, base_unit) ? { base_quantity, base_unit } : null;
  return { id, name, category_code, basis, brand: isTextOrNull(brand) ? brand : null, origin: isTextOrNull(origin) ? origin : null, ...spec };
}

export async function fetchProduct(
  id: string,
  { baseUrl = getApiBaseUrl(), fetcher = fetch }: { baseUrl?: URL | null; fetcher?: typeof fetch } = {},
): Promise<ProductResult> {
  if (!UUID.test(id)) return { kind: "missing" };
  if (!baseUrl) return { kind: "error" };
  try {
    const response = await fetcher(new URL(`/api/v1/products/${id}`, baseUrl), {
      cache: "no-store",
      headers: { accept: "application/json" },
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (response.status === 404) return { kind: "missing" };
    const product = response.ok ? parseProduct(await response.json()) : null;
    return product ? { kind: "ok", product } : { kind: "error" };
  } catch {
    return { kind: "error" };
  }
}

export const toRecent = (p: Product): RecentProduct => ({
  product_id: p.id,
  name: p.name,
  spec: productText(p),
  category_code: p.category_code,
});
