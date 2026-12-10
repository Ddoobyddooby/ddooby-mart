import type { Metadata } from "next";
import { ComingSoon } from "@/components/state/coming-soon";

export const metadata: Metadata = { title: "가격 체크" };

export default function Page() {
  return <ComingSoon title="가격 체크" description="매장에서 본 가격을 입력해 비교하는 화면이에요." />;
}
