"use client";

import { useEffect } from "react";
import { forgetOfflineProduct, forgetOfflineRegion } from "@/lib/offline/store";

/** 서버가 없다고 답한 상품이나 지역의 오프라인 사본을 지운다. 조회에 실패한 화면에는 두지 않는다. 아무것도 그리지 않는다. */
export function ForgetSaved({ productId, regionCode }: { productId?: string; regionCode?: string }) {
  useEffect(() => {
    if (productId) void forgetOfflineProduct(productId);
    if (regionCode) void forgetOfflineRegion(regionCode);
  }, [productId, regionCode]);
  return null;
}
