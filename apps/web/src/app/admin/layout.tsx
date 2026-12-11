import type { Metadata } from "next";

/**
 * 관리자 화면 레이아웃: 소비자 하단 탭과 분리. 항상 동적 렌더·캐시 금지(PLAN 4절 관리자 network-only/no-store).
 * 접근 확인은 각 페이지가 requireAdmin()으로 한다.
 */
export const dynamic = "force-dynamic";
export const fetchCache = "force-no-store";

export const metadata: Metadata = {
  title: { default: "관리자", template: "%s · 관리자" },
  robots: { index: false, follow: false },
};

export default function AdminLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <div className="flex min-h-dvh flex-col bg-muted">{children}</div>;
}
