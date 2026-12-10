import type { Metadata } from "next";
import { ComingSoon } from "@/components/state/coming-soon";

export const metadata: Metadata = { title: "지역 선택" };

export default function Page() {
  return <ComingSoon title="지역 선택" />;
}
