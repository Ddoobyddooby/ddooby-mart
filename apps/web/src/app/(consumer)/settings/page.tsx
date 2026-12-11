import type { Metadata } from "next";
import { ComingSoon } from "@/components/state/coming-soon";

export const metadata: Metadata = { title: "설정" };

export default function Page() {
  return <ComingSoon title="설정" />;
}
