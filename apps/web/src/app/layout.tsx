import type { Metadata, Viewport } from "next";
import "pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css";
import "./globals.css";
import { BottomNav } from "@/components/layout/bottom-nav";

export const metadata: Metadata = {
  title: { default: "동네 장보기 가격 비교", template: "%s · 동네 장보기 가격 비교" },
  description: "동네마트 가격과 할인 정보를 비교해 합리적인 장보기를 돕습니다.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#e4efea",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="ko">
      <body className="antialiased">
        <div className="mx-auto flex min-h-dvh w-full max-w-[480px] flex-col bg-background shadow-sm">
          {children}
        </div>
        <BottomNav />
      </body>
    </html>
  );
}
