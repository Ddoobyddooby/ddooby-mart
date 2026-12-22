/**
 * 오늘 특가 읽기와 갱신. 브라우저에서 같은 출처 프록시로 부른다(캐시·토큰 없음).
 * 언제까지 보여 줄지는 서버가 정한다(`display_until`, contract 5.14). 여기서는 그 시각을 지키기만 한다.
 */
import type { Schema } from "@ddooby-mart/api-client";

import { SOURCE_LABELS, UNIT_LABELS } from "@/lib/consumer/offer-text";

export type Offer = Schema<"Offer">;
export type OfferPage = Schema<"OfferPage">;

export const HOME_DEAL_LIMIT = 3;

// ───────────────────────────── 응답 검사 ─────────────────────────────
// 하나라도 어긋나면 일부만 보여 주지 않고 섹션 실패로 돌린다(리뷰 S2-4). 화면 코드는 검사를 통과한 값만 받는다.

type Obj = Record<string, unknown>;
const isObj = (v: unknown): v is Obj => typeof v === "object" && v !== null && !Array.isArray(v);
const isText = (v: unknown): v is string => typeof v === "string" && v.trim() !== "";
const isTextOrNull = (v: unknown) => v === null || isText(v);
const isCount = (v: unknown, min: number) => Number.isInteger(v) && (v as number) >= min;
const isPositive = (v: unknown) => typeof v === "string" && v.length <= 40 && /^\d+(\.\d+)?$/.test(v) && /[1-9]/.test(v);
const isWon = (v: unknown) => isPositive(v) && !(v as string).includes(".");
/** 서버가 소수 두 자리로 반올림한 단가. 양수도 0.00이 될 수 있어 0을 허용한다(contract 1.1, 재리뷰 S2-R1-1). */
const isUnitValue = (v: unknown) => typeof v === "string" && v.length <= 40 && /^\d+\.\d{2}$/.test(v);
const isTime = (v: unknown): v is string =>
  typeof v === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)$/.test(v) && !Number.isNaN(Date.parse(v));
const isKeyOf = (labels: object, v: unknown) => typeof v === "string" && Object.hasOwn(labels, v);

const TYPES: Record<Offer["price_type"], true> = { PROMOTION: true, MEMBER: true, CARD: true, BULK: true, MULTIBUY: true, CLEARANCE: true };

/** 유형별 필수 조건(contract 5.3). 다른 유형에 붙은 조건도 화면에서 빠지게 되므로 거부한다. */
function validTerms(o: Obj): boolean {
  const c = o.conditions;
  if (!isObj(c)) return false;
  const type = o.price_type;
  return (
    isTextOrNull(c.description) &&
    ((type !== "MEMBER" && type !== "CARD") || c.description !== null) &&
    (type === "CARD" ? isTextOrNull(c.card_issuer) : c.card_issuer === null) &&
    (type === "BULK" ? isCount(c.bundle_quantity, 2) : c.bundle_quantity === null) &&
    (type === "MULTIBUY" ? isCount(o.buy_count, 1) && isCount(o.free_count, 1) : o.buy_count === null && o.free_count === null) &&
    (c.purchase_limit === null || isCount(c.purchase_limit, 1))
  );
}

function validOffer(o: unknown, asOf: number): o is Offer {
  if (!isObj(o)) return false;
  const { unit_price: unit, store, product: p } = o;
  return (
    isText(o.price_id) && isKeyOf(TYPES, o.price_type) && isWon(o.sale_price) && validTerms(o) &&
    (unit === null || (isObj(unit) && isUnitValue(unit.value) && isPositive(unit.base_quantity) && isKeyOf(UNIT_LABELS, unit.base_unit))) &&
    isTime(o.valid_from) && isTime(o.valid_until) && isTime(o.display_until) && isTime(o.observed_at) &&
    Date.parse(o.valid_from) < Date.parse(o.valid_until) &&
    // 이미 지난 가격을 유효하다고 준 응답은 믿지 않는다(같은 밀리초는 허용)
    Date.parse(o.display_until) >= asOf && Date.parse(o.display_until) <= Date.parse(o.valid_until) &&
    isKeyOf(SOURCE_LABELS, o.source_type) &&
    isObj(store) && isText(store.name) &&
    isObj(p) && isText(p.id) && isText(p.name) && isTextOrNull(p.brand) && isTextOrNull(p.origin) && isText(p.category_code) &&
    isPositive(p.quantity) && isKeyOf(UNIT_LABELS, p.quantity_unit) && isCount(p.pack_count, 1)
  );
}

export function parseOfferPage(data: unknown): OfferPage | null {
  if (!isObj(data) || !isTime(data.as_of) || !Array.isArray(data.items)) return null;
  const asOf = Date.parse(data.as_of);
  return data.items.every((o) => validOffer(o, asOf)) ? (data as OfferPage) : null;
}

export type DealsResult = { kind: "ok"; page: OfferPage } | { kind: "error" } | { kind: "region-gone" };

/** 연결 실패·중단은 예외로 던진다(부르는 쪽인 feed가 실패로 바꾼다). */
export async function fetchHomeDeals(regionCode: string, options: { signal?: AbortSignal; fetcher?: typeof fetch } = {}): Promise<DealsResult> {
  const query = new URLSearchParams({ region: regionCode, limit: String(HOME_DEAL_LIMIT) });
  const response = await (options.fetcher ?? fetch)(`/api/v1/promotions?${query}`, {
    cache: "no-store",
    credentials: "omit",
    headers: { accept: "application/json" },
    signal: options.signal,
  });
  if (response.status === 404) return { kind: "region-gone" };
  const page = response.ok ? parseOfferPage(await response.json()) : null;
  return page ? { kind: "ok", page } : { kind: "error" };
}

// ───────────────────────────── 갱신 ─────────────────────────────

export type DealsState = { kind: "loading" } | { kind: "error" } | { kind: "ok"; page: OfferPage };

const TIMEOUT_MS = 8_000;
const MAX_DELAY_MS = 24 * 60 * 60 * 1000; // setTimeout 상한(약 24.8일)을 넘기지 않게
const RECHECK_AFTER_MS = 60_000;
const LATE_RETRY_MS = 1_000;

/** 지난 시간(ms). 기기 시계를 되돌려도, 절전 중 단조 시계가 멈춰도 짧게 재지 않도록 둘 중 큰 값을 쓴다. */
function stopwatch(): () => number {
  const [wall, mono] = [Date.now(), performance.now()];
  return () => Math.max(Date.now() - wall, performance.now() - mono);
}

/**
 * 한 화면의 특가 상태. 규칙은 하나다: **확인된 가격만 내보낸다.** 다시 읽기 시작하면 앞 가격을 먼저 지우므로
 * 응답이 늦거나 실패해도 기한이 지난 가격이 남지 않는다.
 * 남은 시간은 요청을 보낸 때부터 잰다(서버 판정 시각은 그보다 뒤라 늦게 숨기는 일이 없다).
 */
export function createDealsFeed({
  load,
  onState,
  onRegionGone,
}: {
  load: (signal: AbortSignal) => Promise<DealsResult>;
  onState: (state: DealsState) => void;
  onRegionGone?: () => void;
}) {
  let kind: DealsState["kind"] | "suspended" | "stopped" = "loading";
  let request: AbortController | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let elapsed = stopwatch();
  let remaining = Infinity;

  const emit = (state: DealsState) => {
    kind = state.kind;
    onState(state);
  };
  const cancel = () => {
    clearTimeout(timer);
    request?.abort();
    request = null;
  };

  async function start() {
    if (kind === "stopped") return;
    cancel();
    emit({ kind: "loading" });
    elapsed = stopwatch();
    const mine = new AbortController();
    request = mine;
    // 중단 신호를 무시하는 응답도 기다리지 않는다
    const timedOut = new Promise<DealsResult>((resolve) => {
      timer = setTimeout(() => resolve({ kind: "error" }), TIMEOUT_MS);
    });
    const result = await Promise.race([load(mine.signal), timedOut]).catch((): DealsResult => ({ kind: "error" }));
    if (request !== mine) return; // 그사이 다시 시작했거나 화면을 떠났다
    cancel();

    if (result.kind !== "ok") {
      emit({ kind: "error" });
      if (result.kind === "region-gone") onRegionGone?.();
      return;
    }
    const { items, as_of } = result.page;
    // 목록은 행사 종료순이라 첫 행이 가장 먼저 만료된다는 보장이 없다. 모든 행을 본다
    remaining = Math.min(...items.map((o) => Date.parse(o.display_until) - Date.parse(as_of)));
    const left = remaining - elapsed();
    if (left <= 0) {
      timer = setTimeout(start, LATE_RETRY_MS); // 오는 동안 기한이 지났다: 보여 주지 않고 다시 묻는다
      return;
    }
    emit({ kind: "ok", page: result.page });
    timer = setTimeout(start, Math.min(Math.ceil(left), MAX_DELAY_MS));
  }

  return {
    start: () => void start(),
    /** 화면으로 돌아옴. 보관됐던 화면·실패·오래된 결과·기한이 지난 결과면 다시 읽는다. */
    resume() {
      if (kind === "suspended" || kind === "error" || (kind === "ok" && elapsed() >= Math.min(remaining, RECHECK_AFTER_MS))) void start();
    },
    /** 화면이 보관될 수 있음. 가격을 지우고 멈춘다. */
    suspend() {
      if (kind === "stopped") return;
      cancel();
      emit({ kind: "loading" });
      kind = "suspended";
    },
    stop() {
      cancel();
      kind = "stopped";
    },
  };
}

export type DealsFeed = ReturnType<typeof createDealsFeed>;
