"use server";

import { redirect } from "next/navigation";

import { ADMIN_LOGIN, safeAdminNext } from "@/lib/admin/redirect";
import { createSupabaseServerClient } from "@/lib/supabase/server";

export type LoginState = { error: string | null; email: string };

const MAX_EMAIL = 254;
const MAX_PASSWORD = 128;

/** 실패 사유를 나누지 않는다(계정 존재 여부 노출 금지). 횟수 제한만 따로 안내한다. */
const GENERIC_FAILURE = "이메일 또는 비밀번호를 확인해 주세요.";
const RATE_LIMITED = "로그인 시도가 많아요. 잠시 후 다시 시도해 주세요.";
const UNAVAILABLE = "지금은 로그인할 수 없어요. 잠시 후 다시 시도해 주세요.";

/**
 * 관리자 로그인(Supabase Auth 이메일+비밀번호). 서버 액션이라 Next.js가 Origin을 확인한다.
 * 성공하면 세션 쿠키를 쓰고 next(내부 /admin 경로만)로 이동한다. 관리자 여부는 이동한 페이지가 API로 확인한다.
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

  let failure: string | null = null;
  try {
    const { error } = await supabase.auth.signInWithPassword({ email, password });
    if (error) failure = error.status === 429 ? RATE_LIMITED : error.status && error.status >= 500 ? UNAVAILABLE : GENERIC_FAILURE;
  } catch {
    failure = UNAVAILABLE;
  }
  if (failure) return { error: failure, email };

  redirect(next);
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
