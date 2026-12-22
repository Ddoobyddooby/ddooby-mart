import type { Metadata } from "next";
import Link from "next/link";
import { connection } from "next/server";
import { Button } from "@/components/ui/button";

export const metadata: Metadata = { title: "없는 화면" };

/** 요청 때 렌더해야 CSP nonce가 붙는다((consumer)/layout과 같은 이유). */
export default async function NotFound() {
  await connection();
  return (
    <main className="mx-auto flex min-h-dvh max-w-[480px] flex-col items-center justify-center bg-background px-6 text-center">
      <h1 className="text-xl font-bold">없는 화면이에요</h1>
      <p className="mt-2 text-sm text-muted-foreground">주소를 다시 확인해 주세요.</p>
      <Button asChild size="lg" className="mt-5">
        <Link href="/">홈으로</Link>
      </Button>
    </main>
  );
}
