"use client";

import { useActionState } from "react";
import { LoaderCircle } from "lucide-react";

import { loginAction, type LoginState } from "@/app/admin/actions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const INITIAL: LoginState = { error: null, email: "" };

/** 이메일·비밀번호 폼. 가입 링크 없음(공개 가입 비활성화). */
export function LoginForm({ next }: { next: string }) {
  const [state, formAction, pending] = useActionState(loginAction, INITIAL);
  const errorId = "login-error";
  const invalid = state.error !== null;

  return (
    <form action={formAction} className="mt-6 flex flex-col gap-4" aria-busy={pending} noValidate>
      <input type="hidden" name="next" value={next} />
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="email">이메일</Label>
        <Input
          id="email"
          name="email"
          type="email"
          autoComplete="username"
          inputMode="email"
          required
          defaultValue={state.email}
          aria-invalid={invalid || undefined}
          aria-describedby={invalid ? errorId : undefined}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="password">비밀번호</Label>
        <Input
          id="password"
          name="password"
          type="password"
          autoComplete="current-password"
          required
          aria-invalid={invalid || undefined}
          aria-describedby={invalid ? errorId : undefined}
        />
      </div>
      <p id={errorId} role="alert" className="min-h-5 text-sm font-medium text-red-700">
        {state.error}
      </p>
      <Button type="submit" size="lg" disabled={pending}>
        {pending ? (
          <>
            <LoaderCircle aria-hidden className="animate-spin" />
            로그인 중…
          </>
        ) : (
          "로그인"
        )}
      </Button>
    </form>
  );
}
