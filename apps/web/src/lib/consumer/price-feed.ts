/**
 * 가격 목록의 상태와 갱신(오늘 특가 T21, 상품 검색 T22). 규칙은 하나다: **확인된 가격만 내보낸다.**
 * 다시 읽기 시작하면 앞 가격을 먼저 지우므로 응답이 늦거나 실패해도 기한이 지난 가격이 남지 않는다.
 * 언제까지 보여 줄지는 서버가 정하고, 부르는 쪽이 그 값을 `ttl`로 바꿔 넘긴다.
 */
import type { Wait } from "@/lib/consumer/rate-limit";

/**
 * - ok: `ttl`은 **요청을 시작한 때부터** 가격을 보여 줄 수 있는 시간(ms). 서버 판정 시각은 그보다 뒤라 늦게 숨기는 일이 없다
 * - rejected: 서버가 조건을 거부했다(422). 같은 요청을 다시 보내도 소용없다
 * - busy: 요청이 많아 막혔다(429). 기다릴 시간이 남은 동안 저절로 다시 부르지 않는다
 * - restart: 이어 읽을 수 없어 처음부터 다시 읽어야 한다(더 보기에서만)
 */
export type FeedResult<P> =
  | { kind: "ok"; page: P; ttl: number }
  | { kind: "error" }
  | { kind: "rejected" }
  | { kind: "busy"; wait: Wait }
  | { kind: "region-gone" }
  | { kind: "restart" };

export type FeedState<P, O = null> =
  /** outline: 앞서 보여 준 목록에서 가격을 뺀 것. 처음 읽는 중이면 null */
  | { kind: "loading"; outline: O | null }
  /** wait: 요청이 많아 막혔을 때만 */
  | { kind: "error"; rejected: boolean; wait?: Wait }
  | { kind: "ok"; page: P; more: "idle" | "loading" | "error" };

export type FeedOptions<P, O = null> = {
  load: (signal: AbortSignal, outline: O | null) => Promise<FeedResult<P>>;
  /** 이어 읽어 합친 목록 전체를 돌려준다. `ttl`은 새로 읽은 부분의 것만 */
  loadMore?: (signal: AbortSignal, page: P) => Promise<FeedResult<P>>;
  outlineOf?: (page: P) => O;
  onState: (state: FeedState<P, O>) => void;
  onRegionGone?: () => void;
};

const TIMEOUT_MS = 8_000;
const MAX_DELAY_MS = 24 * 60 * 60 * 1000; // setTimeout 상한(약 24.8일)을 넘기지 않게
const RECHECK_AFTER_MS = 60_000;
const LATE_RETRY_MS = 1_000;

/** 지난 시간(ms). 기기 시계를 되돌려도, 절전 중 단조 시계가 멈춰도 짧게 재지 않도록 둘 중 큰 값을 쓴다. */
export function stopwatch(): () => number {
  const [wall, mono] = [Date.now(), performance.now()];
  return () => Math.max(Date.now() - wall, performance.now() - mono);
}

/** 한 번의 읽기. 실패·시간 초과는 error로 바꾸고, 중단 신호를 무시하는 응답도 기다리지 않는다. */
function attempt<P>(work: (signal: AbortSignal) => Promise<FeedResult<P>>) {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timedOut = new Promise<FeedResult<P>>((resolve) => {
    timer = setTimeout(() => resolve({ kind: "error" }), TIMEOUT_MS);
  });
  return {
    result: Promise.race([work(controller.signal), timedOut]).catch((): FeedResult<P> => ({ kind: "error" })),
    cancel() {
      clearTimeout(timer);
      controller.abort();
    },
  };
}

export function createPriceFeed<P, O = null>({ load, loadMore, outlineOf, onState, onRegionGone }: FeedOptions<P, O>) {
  let kind: FeedState<P, O>["kind"] | "suspended" | "stopped" = "loading";
  let request: { cancel: () => void } | null = null;
  let moreRequest: { cancel: () => void } | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let elapsed = stopwatch();
  /** elapsed()가 이 값에 닿으면 가격을 숨긴다 */
  let deadline = Infinity;
  let page: P | null = null;
  let outline: O | null = null;
  let wait: Wait | undefined;

  const emit = (state: FeedState<P, O>) => {
    kind = state.kind;
    onState(state);
  };
  const cancel = () => {
    clearTimeout(timer);
    request?.cancel();
    moreRequest?.cancel();
    request = moreRequest = null;
  };
  const hide = () => {
    page = null;
    emit({ kind: "loading", outline });
  };
  const fail = (result: Exclude<FeedResult<P>, { kind: "ok" }>) => {
    page = outline = null;
    wait = result.kind === "busy" ? result.wait : undefined;
    emit({ kind: "error", rejected: result.kind === "rejected", ...(wait && { wait }) });
    if (result.kind === "region-gone") onRegionGone?.();
  };

  /** 읽은 목록을 내보내고 숨길 시각을 예약한다. */
  function show(next: P) {
    clearTimeout(timer);
    const left = deadline - elapsed();
    if (left <= 0) {
      // 오는 동안 기한이 지났다: 보여 주지 않고 다시 묻는다
      if (page !== null) hide();
      timer = setTimeout(start, LATE_RETRY_MS);
      return;
    }
    page = next;
    outline = outlineOf?.(next) ?? null;
    emit({ kind: "ok", page: next, more: "idle" });
    timer = setTimeout(start, Math.min(Math.ceil(left), MAX_DELAY_MS));
  }

  async function start() {
    if (kind === "stopped") return;
    cancel();
    hide();
    elapsed = stopwatch();
    const mine = attempt((signal) => load(signal, outline));
    request = mine;
    const result = await mine.result;
    if (request !== mine) return; // 그사이 다시 시작했거나 화면을 떠났다
    cancel();
    if (result.kind !== "ok") return fail(result);
    deadline = result.ttl;
    show(result.page);
  }

  async function more() {
    const base = page;
    if (!loadMore || kind !== "ok" || base === null || moreRequest) return;
    emit({ kind: "ok", page: base, more: "loading" });
    const startedAt = elapsed();
    const mine = attempt((signal) => loadMore(signal, base));
    moreRequest = mine;
    const result = await mine.result;
    if (moreRequest !== mine) return; // 그사이 앞 가격의 기한이 지났거나 조건이 바뀌었다
    mine.cancel();
    moreRequest = null;
    if (result.kind === "restart") return void start();
    if (result.kind === "region-gone") {
      cancel();
      return fail(result);
    }
    if (result.kind !== "ok") return emit({ kind: "ok", page: base, more: "error" });
    deadline = Math.min(deadline, startedAt + result.ttl);
    show(result.page);
  }

  return {
    start: () => void start(),
    more: () => void more(),
    /** 화면으로 돌아옴. 보관됐던 화면·실패·오래된 결과·기한이 지난 결과면 다시 읽는다. 막혀서 기다리는 중이면 그대로 둔다. */
    resume() {
      if (kind === "error" && wait && wait.left() > 0) return;
      if (kind === "suspended" || kind === "error" || (kind === "ok" && elapsed() >= Math.min(deadline, RECHECK_AFTER_MS))) void start();
    },
    /** 화면이 보관될 수 있음. 가격을 지우고 멈춘다. */
    suspend() {
      if (kind === "stopped") return;
      cancel();
      hide();
      kind = "suspended";
    },
    stop() {
      cancel();
      kind = "stopped";
    },
  };
}

export type PriceFeed = ReturnType<typeof createPriceFeed>;
