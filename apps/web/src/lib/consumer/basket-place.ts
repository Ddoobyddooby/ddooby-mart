import { withRegion } from "@/lib/consumer/region";

export const BASKET_PATH = "/basket";
export const basketHref = (regionCode: string) => withRegion(BASKET_PATH, regionCode);
