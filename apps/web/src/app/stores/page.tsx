import type { Metadata } from "next";
import { ComingSoon } from "@/components/state/coming-soon";

export const metadata: Metadata = { title: "마트" };

export default function Page() {
  return <ComingSoon title="마트" description="지역 마트 목록 화면이에요." />;
}
