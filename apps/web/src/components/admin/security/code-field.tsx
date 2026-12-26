import { LoaderCircle } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

/** 숫자 6자리 입력칸, 오류, 제출 버튼. 로그인의 숫자 확인과 앱 등록이 함께 쓴다. */
export function CodeField({ error, pending, submitLabel }: { error: string | null; pending: boolean; submitLabel: string }) {
  return (
    <>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="code">숫자 6자리</Label>
        <Input
          id="code"
          name="code"
          type="text"
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={10}
          required
          autoFocus
          aria-invalid={error !== null || undefined}
          aria-describedby={error ? "code-error" : undefined}
          className="text-xl font-bold tracking-[0.3em] tabular-nums"
        />
      </div>
      <p id="code-error" role="alert" className="min-h-5 text-sm font-medium text-red-700">
        {error}
      </p>
      <Button type="submit" size="lg" disabled={pending}>
        {pending ? (
          <>
            <LoaderCircle aria-hidden className="animate-spin" />
            확인 중…
          </>
        ) : (
          submitLabel
        )}
      </Button>
    </>
  );
}
