"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";
import { Button } from "@/components/ui/button";

export function RetryButton() {
  const router = useRouter();
  const [pending, start] = useTransition();
  return (
    <Button type="button" variant="outline" size="lg" aria-disabled={pending} onClick={() => !pending && start(() => router.refresh())}>
      {pending ? "불러오는 중" : "다시 시도"}
    </Button>
  );
}
