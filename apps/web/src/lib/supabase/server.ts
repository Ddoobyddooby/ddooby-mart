import { createServerClient } from "@supabase/ssr";
import { cookies } from "next/headers";

import { getSupabasePublicEnv } from "@/lib/env";
import { SESSION_COOKIE_OPTIONS } from "@/lib/supabase/cookies";

/**
 * 서버 컴포넌트·서버 액션·라우트 핸들러용 Supabase 클라이언트(쿠키 세션).
 * 환경변수가 없으면 null. 서버 컴포넌트에서는 쿠키를 쓸 수 없어 setAll이 실패할 수 있는데,
 * 세션 갱신 쿠키는 src/proxy.ts가 먼저 써 두므로 무시한다.
 */
export async function createSupabaseServerClient() {
  const env = getSupabasePublicEnv();
  if (!env) return null;
  const cookieStore = await cookies();
  return createServerClient(env.url, env.publishableKey, {
    cookieOptions: SESSION_COOKIE_OPTIONS,
    cookies: {
      getAll() {
        return cookieStore.getAll();
      },
      setAll(cookiesToSet) {
        try {
          for (const { name, value, options } of cookiesToSet) cookieStore.set(name, value, options);
        } catch {
          // 서버 컴포넌트 렌더 중에는 쿠키를 쓸 수 없다. proxy.ts가 갱신을 맡는다.
        }
      },
    },
  });
}

/**
 * 쿠키 세션의 access token. 웹은 토큰을 검증하지 않고 FastAPI에 그대로 넘긴다(검증·권한 판단은 API).
 * 만료된 토큰은 getSession이 refresh token으로 갱신한다.
 */
export async function getSessionAccessToken(): Promise<string | null> {
  const supabase = await createSupabaseServerClient();
  if (!supabase) return null;
  try {
    const { data } = await supabase.auth.getSession();
    return data.session?.access_token ?? null;
  } catch {
    return null;
  }
}
