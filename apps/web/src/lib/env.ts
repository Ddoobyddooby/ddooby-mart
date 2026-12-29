/**
 * 서버에서 읽는 환경변수. 값이 없으면 null을 돌려주고 화면이 "확인할 수 없음" 상태를 보여 준다.
 * - NEXT_PUBLIC_SUPABASE_URL: 브라우저가 Storage로 직접 올릴 주소라 공개한다.
 * - SUPABASE_PUBLISHABLE_KEY: 서버 전용(contract 5.21). 브라우저에 있으면 로그인 시도 제한을 거치지 않고 Auth를 부를 수 있다.
 *   secret key는 웹에서 쓰지 않는다(CLAUDE.md "데이터 출처와 레퍼런스").
 * - INTERNAL_API_KEY·CLIENT_IP_HEADER: 서버 전용(로그인 시도 제한, 공개 계산 경로의 빈도 제한 contract 5.23).
 * - API_BASE_URL: 서버 전용. 브라우저는 FastAPI를 직접 부르지 않고 같은 출처 프록시(/api/v1/*)를 거친다.
 */
export function getSupabaseEnv(): { url: string; publishableKey: string } | null {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const publishableKey = process.env.SUPABASE_PUBLISHABLE_KEY;
  if (!url || !publishableKey) return null;
  return { url, publishableKey };
}

/**
 * 웹 서버와 API가 나눈 키. 서버 전용. 짧은 값은 없는 것으로 본다. 없으면 로그인은 진행하지 않고(contract 5.21),
 * 가격 체크·장바구니는 진행하되 API가 "직접 호출" 하나로 센다(5.23).
 */
export function getInternalApiKey(): string | null {
  const key = process.env.INTERNAL_API_KEY;
  return key && key.length >= 32 ? key : null;
}

export function getApiBaseUrl(): URL | null {
  const raw = process.env.API_BASE_URL;
  if (!raw) return null;
  try {
    const url = new URL(raw);
    if (url.protocol !== "http:" && url.protocol !== "https:") return null;
    return url;
  } catch {
    return null;
  }
}
