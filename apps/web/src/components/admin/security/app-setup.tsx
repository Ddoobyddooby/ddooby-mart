"use client";

import { useActionState, useState } from "react";
import { LoaderCircle } from "lucide-react";

import { confirmAppAction, startAppAction, type CodeState, type StartState } from "@/app/admin/security-actions";
import { CodeField } from "@/components/admin/security/code-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { APP_NAME_MAX, spacedSecret, type NewApp } from "@/lib/admin/mfa";

type Stage = { stage: "login" | "security"; next: string };

type Props = Stage & { defaultName: string };

/** 인증 앱 등록: 이름 → QR·키 → 숫자. 키는 이 화면의 상태에만 있어 새로고침하면 사라지고 처음부터 다시 한다. */
export function AppSetup(props: Props) {
  const [round, setRound] = useState(0);
  return <Setup key={round} {...props} onRestart={() => setRound(round + 1)} />;
}

function Setup({ stage, next, defaultName, onRestart }: Props & { onRestart: () => void }) {
  const [state, action, pending] = useActionState(startAppAction.bind(null, stage, next), { error: null, app: null } satisfies StartState);
  return (
    <>
      <form action={action} className="mt-6 flex flex-col gap-4" aria-busy={pending} noValidate>
        {state.app ? null : (
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="app-name">이 앱의 이름</Label>
            <Input id="app-name" name="name" defaultValue={defaultName} maxLength={APP_NAME_MAX} autoComplete="off" aria-invalid={state.error !== null || undefined} aria-describedby="app-name-note" />
            <p id="app-name-note" className="text-sm text-muted-foreground">
              나중에 구분할 수 있게 기기 이름을 적어 주세요.
            </p>
            <p role="alert" className="min-h-5 text-sm font-medium text-red-700">
              {state.error}
            </p>
            <Button type="submit" size="lg" disabled={pending}>
              {pending ? (
                <>
                  <LoaderCircle aria-hidden className="animate-spin" />
                  준비 중…
                </>
              ) : (
                "등록 시작"
              )}
            </Button>
          </div>
        )}
      </form>
      {state.app ? <ScanAndConfirm key={state.app.factorId} app={state.app} stage={stage} next={next} onRestart={onRestart} /> : null}
    </>
  );
}

function ScanAndConfirm({ app, stage, next, onRestart }: Stage & { app: NewApp; onRestart: () => void }) {
  const [state, action, pending] = useActionState(confirmAppAction.bind(null, stage, next), { error: null } satisfies CodeState);
  return (
    <div>
      <p className="text-sm">인증 앱(Google Authenticator 등)에서 계정 추가를 누르고 QR을 찍어 주세요.</p>
      {/* eslint-disable-next-line @next/next/no-img-element -- 응답에 든 data: 그림이라 최적화할 것이 없다 */}
      <img src={app.qr} alt="인증 앱 등록 QR" width={192} height={192} className="mx-auto mt-4 size-48 rounded-lg border bg-white p-2" />
      <p className="mt-4 text-sm font-semibold">QR을 찍을 수 없으면 이 키를 직접 입력해 주세요.</p>
      <p translate="no" className="mt-1.5 rounded-lg bg-muted px-3 py-2.5 font-mono text-sm break-words select-all">
        {spacedSecret(app.secret)}
      </p>
      <p className="mt-1.5 text-sm text-muted-foreground">이 키를 아는 사람은 숫자를 만들 수 있어요. 다른 사람에게 보여 주지 마세요.</p>
      <form action={action} className="mt-6 flex flex-col gap-4" aria-busy={pending} noValidate>
        <input type="hidden" name="factorId" value={app.factorId} />
        <CodeField error={state.error} pending={pending} submitLabel="등록 마치기" />
      </form>
      <Button type="button" variant={state.restart ? "default" : "ghost"} className="mt-2 w-full" disabled={pending} onClick={onRestart}>
        처음부터 다시
      </Button>
    </div>
  );
}
