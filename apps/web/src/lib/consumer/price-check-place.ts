/**
 * 가격 체크의 두 단계(입력 → 결과)와 방문 기록. 결과는 한 칸 쌓여서 뒤로 가면 입력 화면이다.
 * 입력한 값은 이 모듈의 메모리에만 있고 방문 기록에는 뜻 없는 열쇠만 남는다. 새로 고침하면 값이 사라져 입력 화면이 나온다.
 */
import type { CheckDraft } from "@/lib/consumer/price-check";
import { withRegion } from "@/lib/consumer/region";

export const CHECK_PATH = "/price-check";
export const PRODUCT_PARAM = "product";
export const STEP_PARAM = "step";
export const RESULT_STEP = "result";

export const checkHref = (productId: string, regionCode: string) =>
  withRegion(`${CHECK_PATH}?${new URLSearchParams({ [PRODUCT_PARAM]: productId })}`, regionCode);
const resultHref = (productId: string, regionCode: string) =>
  withRegion(`${CHECK_PATH}?${new URLSearchParams({ [PRODUCT_PARAM]: productId, [STEP_PARAM]: RESULT_STEP })}`, regionCode);

/** 바코드 스캔을 어디서 열었는지. 가격 체크 탭에서 열면 상품을 찾은 뒤 가격 입력으로 간다(사용자 결정) */
const SCAN_PARAM = "for";
export const scanHref = (regionCode: string) => withRegion(`${CHECK_PATH}/scan?${SCAN_PARAM}=check`, regionCode);
export const isScanForCheck = (params: Record<string, string | string[] | undefined>) => params[SCAN_PARAM] === "check";

/** afterInput: 바로 앞 기록이 같은 상품의 입력 화면이다 */
type Saved = { key: string; productId: string; afterInput: boolean };
type Win = {
  history: Pick<History, "state" | "replaceState" | "pushState" | "back">;
  location: Pick<Location, "pathname" | "search">;
};

const FIELD = "priceCheck";
const drafts = new Map<string, CheckDraft>();
const newKey = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;

/** 화면이 바뀌는 중에는 앞 화면의 기록이 보인다. 주소까지 맞을 때만 읽는다. */
function savedOf(productId: string, { history, location }: Win): Saved | null {
  if (location.pathname !== CHECK_PATH || new URLSearchParams(location.search).get(PRODUCT_PARAM) !== productId) return null;
  const saved = (history.state as Record<string, unknown> | null)?.[FIELD] as Saved | undefined;
  return saved?.productId === productId ? saved : null;
}

/** 이 방문 기록에서 입력했던 값. 새로 연 화면이거나 새로 고침했으면 null */
export function recallDraft(productId: string, win: Win = window): CheckDraft | null {
  const saved = savedOf(productId, win);
  return (saved && drafts.get(saved.key)) ?? null;
}

/** 결과로 넘어간다. 새로 고침한 결과 주소에서 다시 입력했으면 기록을 늘리지 않는다. */
export function openResult(productId: string, regionCode: string, draft: CheckDraft, win: Win = window): void {
  const { history, location } = win;
  if (location.pathname !== CHECK_PATH) return; // 이미 다른 화면으로 떠나는 중
  const saved = savedOf(productId, win);
  const entry: Saved = { key: saved?.key ?? newKey(), productId, afterInput: saved?.afterInput ?? false };
  drafts.set(entry.key, draft);
  // Next가 같은 객체에 둔 값을 지우지 않는다
  history.replaceState({ ...(history.state as object | null), [FIELD]: entry }, "");
  if (new URLSearchParams(location.search).get(STEP_PARAM) === RESULT_STEP) return;
  history.pushState({ [FIELD]: { ...entry, afterInput: true } }, "", resultHref(productId, regionCode));
}

/** 결과에서 입력으로. 결과 주소를 바로 열었으면 뒤에 입력 화면이 없어 주소만 바꾼다. */
export function backToInput(productId: string, regionCode: string, win: Win = window): void {
  const saved = savedOf(productId, win);
  if (saved?.afterInput) return win.history.back();
  win.history.replaceState(saved ? { [FIELD]: saved } : null, "", checkHref(productId, regionCode));
}
