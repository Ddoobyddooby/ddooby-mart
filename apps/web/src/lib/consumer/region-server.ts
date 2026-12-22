/** 서버 전용. 한 요청에서 지역 목록은 한 번만 읽는다(React cache). */
import { cache } from "react";

import { fetchRegions } from "@/lib/consumer/public-api";
import { requestedRegion, resolveRegion, type RegionState } from "@/lib/consumer/region";

export const loadRegions = cache(() => fetchRegions());

export async function loadRegionState(
  searchParams: Promise<Record<string, string | string[] | undefined>>,
): Promise<RegionState> {
  const { region } = await searchParams;
  return resolveRegion(requestedRegion(region), await loadRegions());
}
