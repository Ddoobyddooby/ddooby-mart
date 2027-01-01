import type { Metadata } from "next";
import { connection } from "next/server";
import { ScriptNotice } from "@/components/state/script-notice";
import { OfflineScreen } from "@/features/offline/offline-screen";

export const metadata: Metadata = { title: "오프라인", robots: { index: false } };

/**
 * 서비스 워커(src/sw/sw.js)가 미리 받아 두었다가 화면 이동이 네트워크 문제로 실패하면 그 주소에 대신 보인다.
 * 하단 탭은 지금 주소를 서버에서 그려 어긋나므로 (consumer) 레이아웃 밖에 둔다. CSP nonce는 함께 저장한 응답 헤더와 짝이 맞는다.
 */
export default async function Page() {
  await connection();
  return (
    <div className="consumer">
      <div className="mx-auto min-h-dvh w-full max-w-[480px] bg-background pb-10 text-foreground shadow-sm min-[800px]:max-w-none">
        <OfflineScreen />
        <ScriptNotice />
      </div>
    </div>
  );
}
