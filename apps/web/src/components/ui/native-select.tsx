import * as React from "react";

import { cn } from "@/lib/utils";

/** 브라우저 기본 select(키보드·스크린리더 동작을 그대로 쓴다). 모양은 Input과 맞추고 화살표만 직접 그린다(기본 화살표는 테두리에 붙는다). */
function NativeSelect({ className, ...props }: React.ComponentProps<"select">) {
  return (
    <select
      data-slot="native-select"
      className={cn(
        "select-chevron h-11 w-full min-w-0 rounded-lg border border-border bg-surface pl-3 text-base text-ellipsis text-foreground outline-none focus-visible:ring-[3px] focus-visible:ring-ring disabled:opacity-50 aria-invalid:border-red-700",
        className,
        "pr-9", // 화살표 자리. px-2 같은 여백을 넘겨도 지워지지 않게 마지막에 둔다
      )}
      {...props}
    />
  );
}

export { NativeSelect };
