import type { Metadata, Viewport } from "next";
import "pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "동네 장보기 가격 비교", template: "%s · 동네 장보기 가격 비교" },
  description: "동네마트 가격과 할인 정보를 비교해 합리적인 장보기를 돕습니다.",
  icons: { icon: "/icons/icon-192.png", apple: "/icons/apple-touch-icon.png" },
  appleWebApp: { title: "동네 장보기" },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#e4efea",
};

/** 공통 뼈대만 둔다. 소비자 화면은 (consumer)/layout, 관리자 화면은 admin/layout이 각자 레이아웃을 가진다. */
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="ko">
      <body className="antialiased">{children}</body>
    </html>
  );
}
