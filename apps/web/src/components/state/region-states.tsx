import Link from "next/link";
import { MapPin } from "lucide-react";
import { RetryButton } from "@/components/state/retry-button";
import { Button } from "@/components/ui/button";
import { ForgetSaved } from "@/features/offline/forget-saved";

/** 미지원 지역(시안 unsupported). 특가·카테고리·최근 조회는 숨기고, 저장해 둔 그 지역의 가격도 지운다. */
export function UnsupportedRegionState({ code }: { code: string }) {
  return (
    <RegionMessage title="데이터 없음" action={<Button asChild size="lg"><Link href="/region">지역 다시 선택</Link></Button>}>
      <ForgetSaved regionCode={code} />
      이 지역의 가격과 행사 정보가 없어요.
      <br />
      지원 지역을 선택해 주세요.
    </RegionMessage>
  );
}

/** 지역 목록을 읽지 못함. 미지원이라고 말하지 않는다. */
export function RegionErrorState() {
  return (
    <RegionMessage alert title="정보를 불러오지 못했어요" action={<RetryButton />}>
      잠시 후 다시 시도해 주세요.
    </RegionMessage>
  );
}

function RegionMessage({ title, alert, action, children }: { title: string; alert?: boolean; action: React.ReactNode; children: React.ReactNode }) {
  return (
    <section role={alert ? "alert" : undefined} className="mx-auto flex w-full max-w-[440px] flex-col items-center px-6 pt-24 pb-12 text-center">
      <MapPin aria-hidden="true" className="mb-3 size-14 text-primary" strokeWidth={1.75} />
      <h2 className="text-[22px] font-bold">{title}</h2>
      <p className="mt-2 mb-6 text-sm text-muted-foreground">{children}</p>
      {action}
    </section>
  );
}
