import type { Metadata } from "next";
import { ComingSoon } from "@/components/state/coming-soon";

export const metadata: Metadata = { title: "가격비교" };

export default function Page() {
  return <ComingSoon title="가격비교" description="상품 이름·카테고리·바코드로 가격을 비교하는 화면이에요." />;
}
