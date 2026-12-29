"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { calculationLimit, type Wait } from "@/lib/consumer/rate-limit";

const secondsLeft = (wait: Wait) => (wait.seconds === null ? 0 : Math.ceil(wait.left() / 1000));

/** 요청이 많아 막힘(429). 기다릴 때를 알리고, 저절로 다시 부르지 않는다. 남은 초는 눈으로만 줄고 스크린리더에는 처음과 끝에만 알린다. */
export function BusyNotice({ wait, onRetry }: { wait: Wait; onRetry: () => void }) {
  const [left, setLeft] = useState(() => secondsLeft(wait));
  const [first] = useState(left);
  useEffect(() => {
    if (wait.seconds === null) return;
    const timer = setInterval(() => {
      const next = secondsLeft(wait);
      setLeft(next);
      if (next === 0) clearInterval(timer);
    }, 250);
    return () => clearInterval(timer);
  }, [wait]);

  const when = (seconds: number) =>
    wait.seconds === null ? "잠시 뒤에 다시 시도해 주세요." : seconds > 0 ? `${seconds}초 뒤에 다시 시도할 수 있어요.` : "이제 다시 시도할 수 있어요.";
  return (
    <div className="flex flex-col items-center gap-3 border-b py-8 text-center text-sm">
      <div aria-hidden="true">
        <p className="font-bold">요청이 잠시 많았어요</p>
        <p className="mt-1 tabular-nums">{when(left)}</p>
      </div>
      <p role="alert" className="sr-only">
        요청이 잠시 많았어요. {when(left > 0 ? first : 0)}
      </p>
      <Button
        type="button"
        variant="outline"
        size="lg"
        aria-disabled={left > 0}
        className="aria-disabled:cursor-default aria-disabled:opacity-50"
        onClick={() => {
          if (left > 0) return;
          calculationLimit.clear();
          onRetry();
        }}
      >
        다시 시도
      </Button>
    </div>
  );
}
