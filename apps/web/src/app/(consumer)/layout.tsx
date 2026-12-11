import { BottomNav } from "@/components/layout/bottom-nav";

/** 소비자 화면: 모바일 폭 가운데 정렬 + 고정 하단 탭 (T02). 관리자 화면(/admin)은 이 레이아웃을 쓰지 않는다. */
export default function ConsumerLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <>
      <div className="mx-auto flex min-h-dvh w-full max-w-[480px] flex-col bg-background shadow-sm">{children}</div>
      <BottomNav />
    </>
  );
}
