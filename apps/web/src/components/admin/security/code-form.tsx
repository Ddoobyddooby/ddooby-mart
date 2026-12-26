"use client";

import { useActionState } from "react";

import { verifyCodeAction, type VerifyState } from "@/app/admin/security-actions";
import { CodeField } from "@/components/admin/security/code-field";

const INITIAL: VerifyState = { error: null, factorId: null };

/** 로그인할 때의 숫자 확인. 앱이 둘이면 어느 앱의 숫자인지 고른다. */
export function CodeForm({ apps, next }: { apps: { id: string; name: string }[]; next: string }) {
  const [state, action, pending] = useActionState(verifyCodeAction, INITIAL);
  // 액션이 끝나면 폼이 기본값으로 돌아간다. 방금 고른 앱을 기본값으로 둬야 같은 앱으로 다시 입력한다
  const chosen = apps.find(({ id }) => id === state.factorId)?.id ?? apps[0]?.id;
  return (
    <form action={action} className="mt-6 flex flex-col gap-4" aria-busy={pending} noValidate>
      <input type="hidden" name="next" value={next} />
      {apps.length === 1 ? (
        <input type="hidden" name="factorId" value={chosen} />
      ) : (
        <fieldset>
          <legend className="text-sm font-semibold">어느 앱의 숫자인가요?</legend>
          {apps.map((app) => (
            <label key={app.id} className="mt-2 flex min-h-11 cursor-pointer items-center gap-2.5 rounded-lg border px-3 py-2 has-checked:border-primary has-checked:bg-accent">
              <input type="radio" name="factorId" value={app.id} defaultChecked={app.id === chosen} className="size-4 accent-primary" />
              <span className="min-w-0 [overflow-wrap:anywhere]">{app.name}</span>
            </label>
          ))}
        </fieldset>
      )}
      <CodeField error={state.error} pending={pending} submitLabel="확인" />
      <p className="text-sm text-muted-foreground">인증 앱을 쓸 수 없으면 서버 담당자에게 초기화를 요청해 주세요.</p>
    </form>
  );
}
