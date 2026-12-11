import Link from "next/link";
import { CircleAlert, Lock } from "lucide-react";

import { logoutAction } from "@/app/admin/actions";
import { Button } from "@/components/ui/button";

/** 403: 로그인은 됐지만 관리자 목록에 없거나 비활성. 사유는 자세히 밝히지 않는다. */
export function AdminForbidden() {
  return (
    <section aria-labelledby="forbidden-title" className="mx-auto mt-10 w-full max-w-md rounded-xl border bg-surface p-6 text-center">
      <Lock aria-hidden className="mx-auto size-10 text-muted-foreground" />
      <h1 id="forbidden-title" className="mt-4 text-xl font-bold">
        권한 없음
      </h1>
      <p className="mt-2 text-sm text-muted-foreground">이 계정으로는 관리자 화면을 볼 수 없어요.</p>
      <div className="mt-6 flex flex-col gap-2 sm:flex-row sm:justify-center">
        <form action={logoutAction}>
          <Button type="submit" className="w-full sm:w-auto">
            다른 계정으로 로그인
          </Button>
        </form>
        <Button asChild variant="outline">
          <Link href="/">홈으로</Link>
        </Button>
      </div>
    </section>
  );
}

/** API에 닿지 못했거나 응답이 계약과 다를 때. */
export function AdminUnavailable({ retryHref }: { retryHref: string }) {
  return (
    <section aria-labelledby="unavailable-title" className="mx-auto mt-10 w-full max-w-md rounded-xl border bg-surface p-6 text-center">
      <CircleAlert aria-hidden className="mx-auto size-10 text-muted-foreground" />
      <h1 id="unavailable-title" className="mt-4 text-xl font-bold">
        관리자 확인 불가
      </h1>
      <p className="mt-2 text-sm text-muted-foreground">지금은 관리자 정보를 확인할 수 없어요. 잠시 후 다시 시도해 주세요.</p>
      <Button asChild className="mt-6">
        <Link href={retryHref}>다시 시도</Link>
      </Button>
    </section>
  );
}
