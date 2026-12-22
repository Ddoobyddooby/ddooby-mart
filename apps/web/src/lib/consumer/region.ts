/** 소비자 화면의 지역(SPEC F-01). 지역은 URL의 `region`이 유일한 기준이다. */

export type Region = { code: string; name: string };

/**
 * - ok: 활성 지역
 * - unsupported: 주소에 적힌 지역이 활성 목록에 없다(기본 지역으로 바꿔 보여 주지 않는다)
 * - error: 지역 목록을 읽지 못해 지원 여부를 모른다
 */
export type RegionState =
  | { kind: "ok"; region: Region }
  | { kind: "unsupported"; code: string }
  | { kind: "error"; code: string };

export const REGION_PARAM = "region";
export const DEFAULT_REGION_CODE = process.env.NEXT_PUBLIC_DEFAULT_REGION_CODE || "dasan-jigeum";

/** 매개변수가 없거나 비었으면 기본 지역, 있으면 그 값 그대로. 여러 번 적혔으면 첫 값. */
export function requestedRegion(param: string | string[] | null | undefined): string {
  return (Array.isArray(param) ? param[0] : param) || DEFAULT_REGION_CODE;
}

export function resolveRegion(code: string, regions: readonly Region[] | null): RegionState {
  if (regions === null) return { kind: "error", code };
  const region = regions.find((r) => r.code === code);
  return region ? { kind: "ok", region } : { kind: "unsupported", code };
}

export function regionCodeOf(state: RegionState): string {
  return state.kind === "ok" ? state.region.code : state.code;
}

/** 내부 링크에 지역을 이어 붙인다. 기본 지역은 주소에 적지 않는다. */
export function withRegion(href: string, code: string): string {
  if (code === DEFAULT_REGION_CODE) return href;
  return `${href}${href.includes("?") ? "&" : "?"}${REGION_PARAM}=${encodeURIComponent(code)}`;
}
