import Link from "next/link";
import { LogOut, ShieldCheck } from "lucide-react";

import { logoutAction } from "@/app/admin/actions";
import { Button } from "@/components/ui/button";

/** 관리자 화면 공통 틀: 상단 바(서비스 이름, 로그아웃) + 본문. 소비자 하단 탭은 없다. */
export function AdminShell({ children, signedIn }: { children: React.ReactNode; signedIn: boolean }) {
  return (
    <>
      <header className="border-b bg-header">
        <div className="mx-auto flex h-14 w-full max-w-5xl items-center justify-between gap-3 px-4 sm:px-6">
          <Link href="/admin" className="flex items-center gap-2 rounded-md font-bold text-primary">
            <ShieldCheck aria-hidden className="size-5" />
            <span>동네 장보기 관리자</span>
          </Link>
          {signedIn ? (
            <form action={logoutAction}>
              <Button type="submit" variant="ghost" size="sm">
                <LogOut aria-hidden />
                로그아웃
              </Button>
            </form>
          ) : null}
        </div>
      </header>
      <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col px-4 py-8 sm:px-6">{children}</main>
    </>
  );
}
