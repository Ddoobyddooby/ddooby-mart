import { connection } from "next/server";
import { BottomNav } from "@/components/layout/bottom-nav";
import { ScriptNotice } from "@/components/state/script-notice";
import { PwaSetup } from "@/features/settings/pwa-setup";

/**
 * 소비자 화면: 모바일은 가운데 480px, 800px부터 넓게(T21). 관리자 화면(/admin)은 이 레이아웃을 쓰지 않는다.
 * CSP nonce는 요청마다 달라 미리 만들어 둔 HTML에는 붙일 수 없다. 그래서 요청 때 렌더한다.
 */
export default async function ConsumerLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  await connection();
  return (
    <div className="consumer">
      <div className="mx-auto flex min-h-dvh w-full max-w-[480px] flex-col bg-background text-foreground shadow-sm min-[800px]:max-w-none">
        <ScriptNotice />
        {children}
      </div>
      <BottomNav />
      <PwaSetup />
    </div>
  );
}
