"use client";

import { Smartphone } from "lucide-react";
import { useRef, useState, useTransition } from "react";

import { removeAppAction } from "@/app/admin/security-actions";
import { ConfirmBox } from "@/components/admin/products/confirm-box";
import { Button } from "@/components/ui/button";
import { formatKstDay, kstDateOf } from "@/lib/admin/kst";
import type { AuthApp } from "@/lib/admin/mfa";

/** 등록한 인증 앱. 하나뿐이면 지우는 버튼 대신 이유를 적는다(서버도 거부한다). */
export function AppList({ apps }: { apps: AuthApp[] }) {
  const [asking, setAsking] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, start] = useTransition();
  const openers = useRef(new Map<string, HTMLButtonElement>());
  const last = apps.length < 2;

  const close = (id: string) => {
    setAsking(null);
    setError(null);
    requestAnimationFrame(() => openers.current.get(id)?.focus());
  };
  return (
    <ul className="mt-3 divide-y rounded-xl border bg-surface">
      {apps.map((app) => (
        <li key={app.id} className="p-4">
          <div className="flex flex-wrap items-center gap-3">
            <Smartphone aria-hidden className="size-5 shrink-0 text-primary" />
            <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
              <p className="font-bold">{app.name}</p>
              <p className="text-sm text-muted-foreground">{formatKstDay(kstDateOf(app.createdAt) ?? "") ?? "날짜 모름"} 등록</p>
            </div>
            {last ? (
              <p className="text-sm text-muted-foreground">마지막 앱이라 지울 수 없어요</p>
            ) : (
              <Button
                ref={(node) => {
                  if (node) openers.current.set(app.id, node);
                  else openers.current.delete(app.id);
                }}
                type="button"
                variant="outline"
                aria-label={`${app.name} 지우기`}
                disabled={pending || asking === app.id}
                onClick={() => {
                  setError(null);
                  setAsking(app.id);
                }}
              >
                지우기
              </Button>
            )}
          </div>
          {asking === app.id && !last ? (
            <ConfirmBox
              title={`‘${app.name}’ 앱을 지울까요?`}
              description="지운 앱의 숫자로는 더 이상 로그인할 수 없어요."
              note="마지막으로 숫자를 확인한 앱이면 남은 앱으로 다시 확인해야 해요."
              confirmLabel="지우기"
              pendingLabel="지우는 중…"
              pending={pending}
              error={error}
              onCancel={() => close(app.id)}
              onConfirm={() =>
                start(async () => {
                  const result = await removeAppAction(app.id);
                  if (result.error) setError(result.error);
                  else setAsking(null);
                })
              }
            />
          ) : null}
        </li>
      ))}
    </ul>
  );
}
