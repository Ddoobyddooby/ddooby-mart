/**
 * 서버에서 읽는 환경변수. 값이 없으면 null을 돌려주고 화면이 "확인할 수 없음" 상태를 보여 준다.
 * - NEXT_PUBLIC_SUPABASE_URL·NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY: 공개 값(브라우저에 노출돼도 되는 값)만.
 *   secret key는 웹에서 쓰지 않는다(CLAUDE.md "데이터 출처와 레퍼런스").
 * - API_BASE_URL: 서버 전용. 브라우저는 FastAPI를 직접 부르지 않고 같은 출처 프록시(/api/v1/*)를 거친다.
 */
export function getSupabasePublicEnv(): { url: string; publishableKey: string } | null {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const publishableKey = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY;
  if (!url || !publishableKey) return null;
  return { url, publishableKey };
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
