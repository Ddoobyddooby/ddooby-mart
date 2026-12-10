import { Beef, Carrot, Egg, Milk, Wheat, type LucideIcon } from "lucide-react";
import type { IconKey } from "@/mocks/home";

const ICONS: Record<IconKey, LucideIcon> = {
  carrot: Carrot,
  beef: Beef,
  milk: Milk,
  wheat: Wheat,
  egg: Egg,
};

/** 장식용 품목 아이콘. 뜻은 옆의 텍스트가 전하므로 스크린리더에서 숨긴다. */
export function ItemIcon({ name, className }: { name: IconKey; className?: string }) {
  const Icon = ICONS[name];
  return <Icon aria-hidden="true" className={className} strokeWidth={1.75} />;
}
