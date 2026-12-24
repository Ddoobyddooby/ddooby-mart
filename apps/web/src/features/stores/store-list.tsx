import { ChevronRight, Store as StoreIcon } from "lucide-react";
import { DetailLink } from "@/features/deals/detail-link";
import { storeHref } from "@/lib/consumer/events";
import type { Store } from "@/lib/consumer/stores";

export function StoreList({ stores, regionCode }: { stores: Store[]; regionCode: string }) {
  return (
    <ul className="divide-y border-b">
      {stores.map(({ id, name, address }) => (
        <li key={id}>
          <DetailLink href={storeHref(id, regionCode)} className="flex min-h-[68px] items-center gap-3 py-3 hover:bg-muted focus-visible:-outline-offset-3">
            <span className="grid size-11 shrink-0 place-items-center rounded-[14px] bg-accent text-primary">
              <StoreIcon aria-hidden="true" className="size-6" strokeWidth={1.75} />
            </span>
            <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
              <strong className="block text-[17px] leading-snug font-bold">{name}</strong>
              <span className="block text-sm text-muted-foreground">{address ?? "등록된 주소가 없어요."}</span>
            </span>
            <ChevronRight aria-hidden="true" className="size-5 shrink-0 text-muted-foreground" />
          </DetailLink>
        </li>
      ))}
    </ul>
  );
}
