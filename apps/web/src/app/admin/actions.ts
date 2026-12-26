"use server";

import { redirect } from "next/navigation";

import { failureText, UNAVAILABLE, verdictOf } from "@/lib/admin/login-attempts";
import { fetchAdminMe } from "@/lib/admin/me";
import { guarded } from "@/lib/admin/mfa-server";
import { ADMIN_LOGIN, adminLoginHref, safeAdminNext } from "@/lib/admin/redirect";
import { getApiBaseUrl } from "@/lib/env";
import { createSupabaseServerClient } from "@/lib/supabase/server";

export type LoginState = { error: string | null; email: string };

const MAX_EMAIL = 254;
const MAX_PASSWORD = 128;

/** 실패 사유를 나누지 않는다(이메일이 있는지, 관리자인지 드러내지 않는다). 횟수 제한만 따로 안내한다. */
const GENERIC_FAILURE = "이메일 또는 비밀번호를 확인해 주세요.";

/**
 * 관리자 로그인(Supabase Auth 이메일+비밀번호). 서버 액션이라 Next.js가 Origin을 확인한다.
 * 시도를 기록한 뒤에만 비밀번호를 확인한다(contract 5.21). 맞으면 세션 쿠키를 쓰고 로그인 주소로 다시 보내
 * 인증 앱의 숫자를 묻는다. 관리자가 아니면 세션을 지우고 틀렸을 때와 같은 문구를 보인다.
 * 비밀번호·토큰은 로그에 남기지 않는다.
 */
export async function loginAction(_prev: LoginState, formData: FormData): Promise<LoginState> {
  const emailRaw = formData.get("email");
  const passwordRaw = formData.get("password");
  const email = typeof emailRaw === "string" ? emailRaw.trim() : "";
  const password = typeof passwordRaw === "string" ? passwordRaw : "";
  const next = safeAdminNext(formData.get("next"));

  if (!email || !password) return { error: "이메일과 비밀번호를 모두 입력해 주세요.", email };
  if (email.length > MAX_EMAIL || password.length > MAX_PASSWORD) return { error: GENERIC_FAILURE, email };

  const supabase = await createSupabaseServerClient();
  if (!supabase) return { error: UNAVAILABLE, email };

  let token: string | null = null;
  const result = await guarded("PASSWORD", email, async () => {
    const { data, error } = await supabase.auth.signInWithPassword({ email, password });
    token = data.session?.access_token ?? null;
    return verdictOf(error);
  });
  if (result.kind !== "ok") return { error: failureText(result, GENERIC_FAILURE), email };

  const { status } = await fetchAdminMe(token, { apiBaseUrl: getApiBaseUrl() });
  if (status !== "mfa_required" && status !== "admin") {
    await supabase.auth.signOut({ scope: "local" }).catch(() => undefined);
    return { error: status === "forbidden" ? GENERIC_FAILURE : UNAVAILABLE, email };
  }
  redirect(adminLoginHref(next));
}

/** 로그아웃: 이 브라우저의 세션만 끝내고 로그인 화면으로. */
export async function logoutAction(): Promise<void> {
  const supabase = await createSupabaseServerClient();
  if (supabase) {
    try {
      await supabase.auth.signOut({ scope: "local" });
    } catch {
      // 서버 쪽 세션 종료가 실패해도 쿠키는 지워진다
    }
  }
  redirect(ADMIN_LOGIN);
}
