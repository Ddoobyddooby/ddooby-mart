/**
 * 공개 API(FastAPI) 읽기. 서버 컴포넌트에서만 부른다(API_BASE_URL은 서버 전용).
 * 세션·쿠키를 읽지 않고 토큰도 싣지 않는다. 실패는 예시 값으로 대신하지 않고 null로 알린다.
 */
import type { Schema } from "@ddooby-mart/api-client";

import type { Region } from "@/lib/consumer/region";
import { getApiBaseUrl } from "@/lib/env";

export type Category = Pick<Schema<"CategoryPublic">, "code" | "name">;
export type Offer = Schema<"Offer">;
export type OfferPage = Schema<"OfferPage">;

export const HOME_DEAL_LIMIT = 3;
const TIMEOUT_MS = 5_000;

type Options = { baseUrl?: URL | null; fetcher?: typeof fetch };

/** 본문 JSON. 연결 실패·시간 초과·200이 아님·JSON 아님은 모두 null. */
async function getJson(path: string, { baseUrl = getApiBaseUrl(), fetcher = fetch }: Options): Promise<unknown> {
  if (!baseUrl) return null;
  try {
    const response = await fetcher(new URL(`/api/v1${path}`, baseUrl), {
      cache: "no-store",
      headers: { accept: "application/json" },
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

function itemsOf<T>(data: unknown, valid: (item: Record<string, unknown>) => boolean): T[] | null {
  const items = (data as { items?: unknown } | null)?.items;
  if (!Array.isArray(items)) return null;
  // 하나라도 모양이 다르면 일부만 보여 주지 않고 실패로 본다
  return items.every((i) => typeof i === "object" && i !== null && valid(i as Record<string, unknown>)) ? (items as T[]) : null;
}

const isText = (value: unknown): value is string => typeof value === "string" && value !== "";
const hasCodeAndName = (i: Record<string, unknown>) => isText(i.code) && isText(i.name);
const isObject = (value: unknown) => typeof value === "object" && value !== null;

export async function fetchRegions(options: Options = {}): Promise<Region[] | null> {
  return itemsOf<Region>(await getJson("/regions", options), hasCodeAndName);
}

export async function fetchCategories(options: Options = {}): Promise<Category[] | null> {
  return itemsOf<Category>(await getJson("/categories", options), hasCodeAndName);
}

export async function fetchHomeDeals(regionCode: string, options: Options = {}): Promise<OfferPage | null> {
  const query = new URLSearchParams({ region: regionCode, limit: String(HOME_DEAL_LIMIT) });
  const data = await getJson(`/promotions?${query}`, options);
  const items = itemsOf<Offer>(
    data,
    (i) =>
      isText(i.price_id) &&
      isText(i.price_type) &&
      isText(i.sale_price) &&
      isText(i.valid_from) &&
      isText(i.valid_until) &&
      isText(i.source_type) &&
      isObject(i.conditions) &&
      isObject(i.store) &&
      isObject(i.product),
  );
  const asOf = (data as { as_of?: unknown } | null)?.as_of;
  return items && isText(asOf) ? (data as OfferPage) : null;
}
