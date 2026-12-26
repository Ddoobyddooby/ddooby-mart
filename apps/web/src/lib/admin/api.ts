/**
 * 서버(서버 컴포넌트·서버 액션)에서 관리자 API를 부르는 공통 함수.
 * 같은 출처 프록시(src/app/api/v1/[...path]/route.ts)와 같은 규칙을 lib/api-proxy.ts 함수로 재사용한다.
 * - 경로는 /api/v1/admin/* 만(buildUpstreamUrl로 점 세그먼트·인코딩 구분자 거부). 토큰은 upstreamAccessToken으로 관리자 경로에만
 * - 헤더 최소 전달(buildUpstreamHeaders: accept·content-type·request id·Authorization만). 쿠키·Host 없음
 * - cache no-store, redirect manual, 시간 제한
 * 토큰은 서버에서만 다루고 브라우저 JS로 내려가지 않는다. 토큰·본문은 로그에 남기지 않는다.
 */
import { buildUpstreamHeaders, buildUpstreamUrl, isAdminPath, newRequestId, upstreamAccessToken } from "@/lib/api-proxy";

/**
 * 분기용 id(UUID일 때만 꺼낸다): productId — 바코드 중복 409의 연결 상품(T07 계약 보완 1),
 * existingPriceId — 가격 중복 409, latestPriceId — 이미 정정된 원본의 최신 정정본(T08 계약 보완 1),
 * newPromotionId — 이미 기간 확정된 행사 409의 새 행사, priceIds — 기간 확정 422 inactive의 가격 id 목록(contract.md 5.3 `price_ids`).
 */
export type ApiErrorDetail = {
  loc: (string | number)[];
  message: string;
  type: string;
  productId?: string;
  existingPriceId?: string;
  latestPriceId?: string;
  newPromotionId?: string;
  priceIds?: string[];
  /** T11 수집(contract 5.5.3): duplicate_image의 기존 수집·이미지, images_not_verified의 이미지 id 목록. */
  existingCollectionId?: string;
  existingImageId?: string;
  imageIds?: string[];
  /** T16 일괄 승인 409(contract 5.12.4): 막힌 품목 */
  itemId?: string;
};

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export type ApiErrorBody = { code: string; details: ApiErrorDetail[] };

export type AdminApiResult =
  | { ok: true; status: number; data: unknown }
  | { ok: false; status: number | null; error: ApiErrorBody | null };

export type AdminApiRequest = {
  method: "GET" | "POST" | "PATCH" | "DELETE";
  /** /api/v1/admin/... 형태. 각 세그먼트는 호출 쪽이 검증한 값이어야 한다. */
  path: string;
  query?: Record<string, string | undefined>;
  body?: unknown;
};

export type AdminApiDeps = {
  apiBaseUrl: URL | null;
  getToken: () => Promise<string | null>;
  fetchImpl?: (input: URL, init: RequestInit) => Promise<Response>;
};

const TIMEOUT_MS = 15000;

export async function callAdminApi(request: AdminApiRequest, deps: AdminApiDeps): Promise<AdminApiResult> {
  if (!isAdminPath(request.path)) return { ok: false, status: null, error: null };
  if (!deps.apiBaseUrl) return { ok: false, status: null, error: null };

  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(request.query ?? {})) {
    if (value !== undefined) search.set(key, value);
  }
  const url = buildUpstreamUrl(deps.apiBaseUrl, request.path, search.size ? `?${search.toString()}` : "");
  if (!url) return { ok: false, status: null, error: null };

  const token = await upstreamAccessToken(request.path, deps.getToken);
  if (!token) return { ok: false, status: 401, error: { code: "UNAUTHORIZED", details: [] } };

  const incoming = new Headers({ accept: "application/json" });
  if (request.body !== undefined) incoming.set("content-type", "application/json");
  const headers = buildUpstreamHeaders(incoming, token);
  headers.set("x-request-id", newRequestId());

  let response: Response;
  try {
    response = await (deps.fetchImpl ?? fetch)(url, {
      method: request.method,
      headers,
      body: request.body === undefined ? undefined : JSON.stringify(request.body),
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch {
    return { ok: false, status: null, error: null };
  }

  const payload: unknown = await response.json().catch(() => null);
  if (response.status >= 200 && response.status < 300) return { ok: true, status: response.status, data: payload };
  if (response.status >= 300 && response.status < 400) return { ok: false, status: null, error: null };
  const error = parseErrorBody(payload);
  return { ok: false, status: sessionStatus(response.status, error), error };
}

export const MFA_REQUIRED = "MFA_REQUIRED";

/**
 * 2단계 인증이 빠진 세션(403 MFA_REQUIRED, contract 5.21)은 권한 없음이 아니라 로그인을 마치지 않은 것이다.
 * 여기서 401로 바꿔 모든 화면과 액션이 이미 있는 로그인 이동을 그대로 쓴다. 로그인 주소가 숫자 확인을 보여 준다.
 */
export const sessionStatus = (status: number, error: ApiErrorBody | null) => (status === 403 && error?.code === MFA_REQUIRED ? 401 : status);

/** 공통 오류 모양 {"error":{code,message,details,request_id}}에서 분기에 필요한 것만. message는 화면에 쓰지 않는다. */
export function parseErrorBody(payload: unknown): ApiErrorBody | null {
  if (typeof payload !== "object" || payload === null) return null;
  const error = (payload as { error?: unknown }).error;
  if (typeof error !== "object" || error === null) return null;
  const { code, details } = error as { code?: unknown; details?: unknown };
  if (typeof code !== "string") return null;
  const parsed: ApiErrorDetail[] = [];
  if (Array.isArray(details)) {
    for (const item of details) {
      if (typeof item !== "object" || item === null) continue;
      const raw = item as { loc?: unknown; message?: unknown; type?: unknown; product_id?: unknown; existing_price_id?: unknown; latest_price_id?: unknown; new_promotion_id?: unknown; price_ids?: unknown; existing_collection_id?: unknown; existing_image_id?: unknown; image_ids?: unknown; item_id?: unknown };
      const { loc, message, type } = raw;
      if (!Array.isArray(loc) || !loc.every((part) => typeof part === "string" || typeof part === "number")) continue;
      const detail: ApiErrorDetail = { loc, message: typeof message === "string" ? message : "", type: typeof type === "string" ? type : "" };
      const uuid = (value: unknown) => (typeof value === "string" && UUID.test(value) ? value : undefined);
      const productId = uuid(raw.product_id);
      const existingPriceId = uuid(raw.existing_price_id);
      const latestPriceId = uuid(raw.latest_price_id);
      if (productId) detail.productId = productId;
      if (existingPriceId) detail.existingPriceId = existingPriceId;
      if (latestPriceId) detail.latestPriceId = latestPriceId;
      const newPromotionId = uuid(raw.new_promotion_id);
      if (newPromotionId) detail.newPromotionId = newPromotionId;
      if (Array.isArray(raw.price_ids)) {
        const priceIds = raw.price_ids.slice(0, 200).map(uuid).filter((id): id is string => Boolean(id));
        if (priceIds.length) detail.priceIds = priceIds;
      }
      const existingCollectionId = uuid(raw.existing_collection_id);
      if (existingCollectionId) detail.existingCollectionId = existingCollectionId;
      const existingImageId = uuid(raw.existing_image_id);
      if (existingImageId) detail.existingImageId = existingImageId;
      const itemId = uuid(raw.item_id);
      if (itemId) detail.itemId = itemId;
      if (Array.isArray(raw.image_ids)) {
        const imageIds = raw.image_ids.slice(0, 10).map(uuid).filter((id): id is string => Boolean(id));
        if (imageIds.length) detail.imageIds = imageIds;
      }
      parsed.push(detail);
    }
  }
  return { code, details: parsed };
}
