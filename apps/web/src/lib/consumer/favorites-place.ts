import { withRegion } from "@/lib/consumer/region";

export const FAVORITES_PATH = "/favorites";
export const favoritesHref = (regionCode: string) => withRegion(FAVORITES_PATH, regionCode);
