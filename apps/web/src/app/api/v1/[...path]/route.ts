import { handleProxyRequest } from "@/lib/api-proxy-handler";
import { getApiBaseUrl, getInternalApiKey } from "@/lib/env";
import { getSessionAccessToken } from "@/lib/supabase/server";

/**
 * 같은 출처 프록시: 브라우저 → /api/v1/* → API_BASE_URL/api/v1/*. 처리 규칙은 lib/api-proxy-handler.ts.
 * 관리자 경로(/api/v1/admin/*)에만 세션 쿠키의 access token을 Authorization에 붙인다. 쿠키·Host는 API로 넘기지 않는다.
 * 가격 체크·장바구니 총액의 POST에만 내부 키와 접속 IP를 붙인다(요청 빈도 제한, contract 5.23).
 * 응답 본문(수집 이미지 바이트 포함)은 버퍼링하지 않고 스트림으로 넘긴다. 토큰·쿠키·본문은 로그에 남기지 않는다.
 */
export const dynamic = "force-dynamic";

function handle(request: Request): Promise<Response> {
  return handleProxyRequest(request, {
    apiBaseUrl: getApiBaseUrl(),
    getToken: getSessionAccessToken,
    internalKey: getInternalApiKey(),
    clientIpHeader: process.env.CLIENT_IP_HEADER,
  });
}

export const GET = handle;
export const HEAD = handle;
export const POST = handle;
export const PUT = handle;
export const PATCH = handle;
export const DELETE = handle;
/** 받지 않는 방식이다(405). 내보내지 않으면 Next.js가 204로 답한다. */
export const OPTIONS = handle;
