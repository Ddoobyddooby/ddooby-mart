import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";

import { isMissingPage } from "@/lib/consumer/missing-page";
import { buildAdminCsp, buildConsumerCsp, newNonce } from "@/lib/csp";
import { getSupabasePublicEnv } from "@/lib/env";
import { SESSION_COOKIE_OPTIONS } from "@/lib/supabase/cookies";

/**
 * Next.js proxy(구 middleware). 하는 일은 세 가지뿐이다.
 * 0. 소비자 화면 응답에 CSP를 붙이고(T21), 없는 상품·마트의 문서는 404로 답한다. 세션·쿠키는 읽지 않는다.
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

/**
 * 화면 안 이동(RSC)인지. 404로 답하면 Next가 문서를 통째로 다시 연다. RSC 헤더는 Next가 proxy에 넘기지 않는다.
 * 서비스 워커를 거친 문서 요청도 sec-fetch-dest가 empty라서 Accept를 함께 본다. 검색 로봇은 sec-fetch-dest가 없다.
 */
function isInPageMove(headers: Headers): boolean {
  return headers.get("sec-fetch-dest") === "empty" && !headers.get("accept")?.includes("text/html");
}

async function consumerPage(request: NextRequest) {
  const csp = buildConsumerCsp({ nonce: newNonce(), dev: process.env.NODE_ENV === "development" });
  // loading.tsx가 있으면 화면이 조회를 마치기 전에 200이 나가므로 문서의 상태는 여기서 정한다. 화면은 그대로 그린다.
  const missing = !isInPageMove(request.headers) && (await isMissingPage(request.nextUrl.pathname));
  const response = nextWithCsp(request, csp, missing ? 404 : 200);
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

function nextWithCsp(request: NextRequest, csp: string, status = 200) {
  const headers = new Headers(request.headers);
  headers.set("content-security-policy", csp);
  return NextResponse.next({ request: { headers }, status });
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
