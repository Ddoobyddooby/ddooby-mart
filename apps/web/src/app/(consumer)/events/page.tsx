import type { Metadata } from "next";
import { ComingSoon } from "@/components/state/coming-soon";

export const metadata: Metadata = { title: "할인" };

export default function Page() {
  return <ComingSoon title="할인" description="진행 중인 행사를 모아 보는 화면이에요." />;
}
