import { CircleCheck, CircleOff } from "lucide-react";

import { cn } from "@/lib/utils";

/** 활성/비활성 배지. 색만이 아니라 글자·아이콘으로도 상태를 알린다(SPEC 5절). */
export function StatusBadge({ active }: { active: boolean }) {
  const Icon = active ? CircleCheck : CircleOff;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-semibold",
        active ? "border-primary/30 bg-accent text-primary" : "border-dashed border-muted-foreground/50 bg-muted text-muted-foreground",
      )}
    >
      <Icon aria-hidden className="size-3.5" />
      {active ? "활성" : "비활성"}
    </span>
  );
}
