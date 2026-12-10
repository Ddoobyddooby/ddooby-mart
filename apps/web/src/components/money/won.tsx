import { Fragment } from "react";
import { formatWon, type Won } from "@/lib/money";
import { cn } from "@/lib/utils";

/**
 * 원 단위 금액 표시. 숫자 변환·포맷은 lib/money.ts의 formatWon 하나만 쓴다.
 * 형식이 틀린 값은 숫자처럼 꾸미지 않고 "가격 확인 불가"로 표시한다.
 */
export function WonAmount({
  value,
  className,
  unitClassName,
}: {
  value: Won;
  className?: string;
  unitClassName?: string;
}) {
  const formatted = formatWon(value);
  if (formatted === null) {
    return (
      <span data-invalid-amount="" className="text-sm font-medium text-muted-foreground">
        가격 확인 불가
      </span>
    );
  }
  return (
    <span className={cn("tabular-nums", className)}>
      {/* 긴 금액은 쉼표 뒤에서 줄바꿈되게 한다(<wbr>). 화면 낭독·복사 텍스트는 그대로다 */}
      {formatted.split(",").map((group, i) => (
        <Fragment key={i}>
          {i > 0 ? (
            <>
              ,<wbr />
            </>
          ) : null}
          {group}
        </Fragment>
      ))}
      <span className={cn("ml-0.5", unitClassName)}>원</span>
    </span>
  );
}
