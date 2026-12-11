import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";

import { getSupabasePublicEnv } from "@/lib/env";
import { SESSION_COOKIE_OPTIONS } from "@/lib/supabase/cookies";

/**
 * Next.js proxy(구 middleware). 하는 일은 두 가지뿐이다.
 * 1. 관리자 화면·관리자 API 프록시 요청 전에 Supabase 세션을 갱신해 쿠키에 다시 쓴다(서버 컴포넌트는 쿠키를 못 쓰므로).
 * 2. /admin 화면 응답에 no-store·noindex를 붙인다.
 * 관리자 여부 판단은 여기서 하지 않는다: 각 /admin 페이지가 /api/v1/admin/me 결과로 판단한다.
 */
export async function proxy(request: NextRequest) {
  let response = NextResponse.next({ request });
  const env = getSupabasePublicEnv();

  if (env) {
    const supabase = createServerClient(env.url, env.publishableKey, {
      cookieOptions: SESSION_COOKIE_OPTIONS,
      cookies: {
        getAll() {
          return request.cookies.getAll();
        },
        setAll(cookiesToSet) {
          for (const { name, value } of cookiesToSet) request.cookies.set(name, value);
          response = NextResponse.next({ request });
          for (const { name, value, options } of cookiesToSet) response.cookies.set(name, value, options);
        },
      },
    });
    // 토큰 검증은 API가 한다. 여기서는 만료된 access token만 갱신한다.
    try {
      await supabase.auth.getSession();
    } catch {
      // 갱신 실패는 로그인 필요 상태로 이어진다. 토큰 값은 남기지 않는다.
    }
  }

  if (request.nextUrl.pathname === "/admin" || request.nextUrl.pathname.startsWith("/admin/")) {
    response.headers.set("Cache-Control", "no-store");
    response.headers.set("X-Robots-Tag", "noindex, nofollow");
  }
  return response;
}

export const config = {
  // 공개 /api/v1/* 는 세션을 갱신하지 않는다(리뷰 S3-1). 관리자 화면과 관리자 API 프록시만.
  matcher: ["/admin", "/admin/:path*", "/api/v1/admin", "/api/v1/admin/:path*"],
};
