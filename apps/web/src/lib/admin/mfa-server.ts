/** 서버 전용. 지금 세션의 인증 앱과 숫자 확인(contract 5.21). 관리자 판정은 늘 API(/admin/me)가 한다. */
import { headers } from "next/headers";

import { clientIpFrom, guardAttempt, verdictOf, type AttemptPurpose, type GuardedResult, type Verdict } from "@/lib/admin/login-attempts";
import { getApiBaseUrl, getInternalApiKey } from "@/lib/env";
import { createSupabaseServerClient } from "@/lib/supabase/server";

type Supabase = NonNullable<Awaited<ReturnType<typeof createSupabaseServerClient>>>;
type Factors = NonNullable<Awaited<ReturnType<Supabase["auth"]["mfa"]["listFactors"]>>["data"]>["all"];

/** gone: 세션이 끝났다(로그아웃·초기화). API는 남은 access token을 15분까지 받으므로 로그인 주소로만 보내면 되돌아온다. unavailable: Auth에 묻지 못했다 */
export type Account = { kind: "ok"; supabase: Supabase; email: string; factors: Factors } | { kind: "gone"; supabase: Supabase } | { kind: "unavailable" };

export async function readAccount(): Promise<Account> {
  const supabase = await createSupabaseServerClient();
  if (!supabase) return { kind: "unavailable" };
  try {
    const { data, error } = await supabase.auth.getUser(); // 쿠키가 아니라 Auth 서버의 답
    if (error) return verdictOf(error) === "wrong" ? { kind: "gone", supabase } : { kind: "unavailable" };
    return data.user.email ? { kind: "ok", supabase, email: data.user.email, factors: data.user.factors ?? [] } : { kind: "unavailable" };
  } catch {
    return { kind: "unavailable" };
  }
}

export async function guarded(purpose: AttemptPurpose, email: string, check: () => Promise<Verdict>): Promise<GuardedResult> {
  const clientIp = clientIpFrom(await headers(), process.env.CLIENT_IP_HEADER);
  return guardAttempt({ purpose, email, clientIp }, check, { apiBaseUrl: getApiBaseUrl(), key: getInternalApiKey() });
}

/** 숫자가 맞으면 세션이 2단계까지 마친 세션으로 바뀐다. 등록 중인 앱이면 등록도 끝난다. */
export function checkCode({ supabase, email }: Extract<Account, { kind: "ok" }>, factorId: string, code: string): Promise<GuardedResult> {
  return guarded("TOTP", email, async () => verdictOf((await supabase.auth.mfa.challengeAndVerify({ factorId, code })).error));
}
