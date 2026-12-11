import * as React from "react";

import { cn } from "@/lib/utils";

/** 브라우저 기본 select(키보드·스크린리더 동작을 그대로 쓴다). 모양은 Input과 맞춘다. */
function NativeSelect({ className, ...props }: React.ComponentProps<"select">) {
  return (
    <select
      data-slot="native-select"
      className={cn(
        "h-11 w-full min-w-0 rounded-lg border border-border bg-surface px-3 text-base text-foreground outline-none focus-visible:ring-[3px] focus-visible:ring-ring disabled:opacity-50 aria-invalid:border-red-700",
        className,
      )}
      {...props}
    />
  );
}

export { NativeSelect };
