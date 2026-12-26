import { createServerClient, type CookieMethodsServer } from "@supabase/ssr";
import { cookies } from "next/headers";

import { getSupabaseEnv } from "@/lib/env";
import { SESSION_COOKIE_OPTIONS } from "@/lib/supabase/cookies";

const AUTH_TIMEOUT_MS = 8_000;

/** Auth가 답하지 않으면 로그인 화면이 끝없이 기다린다. 끊으면 "판정하지 못함"이 되어 시도 기록도 지워진다. */
const fetchWithTimeout: typeof fetch = (input, init) => fetch(input, { ...init, signal: init?.signal ?? AbortSignal.timeout(AUTH_TIMEOUT_MS) });

/**
 * 서버 컴포넌트·서버 액션·라우트 핸들러용 Supabase 클라이언트(쿠키 세션).
 * 환경변수가 없으면 null. 서버 컴포넌트에서는 쿠키를 쓸 수 없어 setAll이 실패할 수 있는데,
 * 세션 갱신 쿠키는 src/proxy.ts가 먼저 써 두므로 무시한다.
 */
export async function createSupabaseServerClient() {
  const env = getSupabaseEnv();
  if (!env) return null;
  const cookieStore = await cookies();
  return createServerClient(env.url, env.publishableKey, {
    cookieOptions: SESSION_COOKIE_OPTIONS,
    global: { fetch: fetchWithTimeout },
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

type CookieChanges = Parameters<NonNullable<CookieMethodsServer["setAll"]>>[0];

/**
 * 로그인용. 세션 쿠키를 바로 쓰지 않고 모아 두었다가 keep()에서만 쓴다. 들이지 않을 계정의 비밀번호가 맞았을 때
 * 응답에 Set-Cookie가 남으면 틀렸을 때와 구분되기 때문이다(contract 5.21).
 */
export async function createLoginClient() {
  const env = getSupabaseEnv();
  if (!env) return null;
  const cookieStore = await cookies();
  const held: CookieChanges = [];
  const supabase = createServerClient(env.url, env.publishableKey, {
    cookieOptions: SESSION_COOKIE_OPTIONS,
    global: { fetch: fetchWithTimeout },
    cookies: { getAll: () => cookieStore.getAll(), setAll: (changes) => void held.push(...changes) },
  });
  return {
    supabase,
    keep() {
      for (const { name, value, options } of held) cookieStore.set(name, value, options);
    },
  };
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
