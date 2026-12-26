import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";

import { buildAdminCsp, buildConsumerCsp, newNonce } from "@/lib/csp";
import { getSupabasePublicEnv } from "@/lib/env";
import { SESSION_COOKIE_OPTIONS } from "@/lib/supabase/cookies";

/**
 * Next.js proxy(구 middleware). 하는 일은 세 가지뿐이다.
 * 0. 소비자 화면 응답에 CSP를 붙인다(T21). 세션·쿠키는 읽지 않는다.
 * 1. 관리자 화면·관리자 API 프록시 요청 전에 Supabase 세션을 갱신해 쿠키에 다시 쓴다(서버 컴포넌트는 쿠키를 못 쓰므로).
 * 2. /admin 화면 응답에 no-store·noindex·CSP(요청마다 nonce, lib/csp.ts)를 붙인다.
 * 관리자 여부 판단은 여기서 하지 않는다: 각 /admin 페이지가 /api/v1/admin/me 결과로 판단한다.
 */
export async function proxy(request: NextRequest) {
  if (!isAdminRequest(request.nextUrl.pathname)) return consumerPage(request);

  const env = getSupabasePublicEnv();
  const adminPage = isAdminPage(request.nextUrl.pathname);
  // 관리자 화면만 CSP(nonce). Next.js가 요청 헤더의 CSP에서 nonce를 읽어 자기 스크립트에 붙인다
  const csp = adminPage ? buildAdminCsp({ nonce: newNonce(), supabaseUrl: env?.url, dev: process.env.NODE_ENV === "development" }) : null;
  const next = () => (csp ? nextWithCsp(request, csp) : NextResponse.next({ request }));
  let response = next();

  if (env) {
    const supabase = createServerClient(env.url, env.publishableKey, {
      cookieOptions: SESSION_COOKIE_OPTIONS,
      cookies: {
        getAll() {
          return request.cookies.getAll();
        },
        setAll(cookiesToSet) {
          for (const { name, value } of cookiesToSet) request.cookies.set(name, value);
          response = next();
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

  if (adminPage) {
    response.headers.set("Cache-Control", "no-store");
    response.headers.set("X-Robots-Tag", "noindex, nofollow");
    if (csp) response.headers.set("Content-Security-Policy", csp);
  }
  return response;
}

function consumerPage(request: NextRequest) {
  const csp = buildConsumerCsp({ nonce: newNonce(), dev: process.env.NODE_ENV === "development" });
  const response = nextWithCsp(request, csp);
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

function nextWithCsp(request: NextRequest, csp: string) {
  const headers = new Headers(request.headers);
  headers.set("content-security-policy", csp);
  return NextResponse.next({ request: { headers } });
}

function isAdminRequest(pathname: string): boolean {
  return isAdminPage(pathname) || pathname === "/api/v1/admin" || pathname.startsWith("/api/v1/admin/");
}

function isAdminPage(pathname: string): boolean {
  return pathname === "/admin" || pathname.startsWith("/admin/");
}

export const config = {
  // 공개 /api/v1/* 는 거치지 않는다(리뷰 S3-1). 마지막 항목은 소비자 화면: API와 Next 내부 경로만 뺀다.
  // 점이 있는 경로도 화면일 수 있어(/products/foo.bar) 확장자로 가르지 않는다. 정적 파일에 CSP가 붙는 것은 해가 없다.
  matcher: ["/admin", "/admin/:path*", "/api/v1/admin", "/api/v1/admin/:path*", "/((?!api/|_next/).*)"],
};
