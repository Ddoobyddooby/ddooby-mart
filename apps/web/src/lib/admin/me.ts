/**
 * GET /api/v1/admin/me 결과를 화면 분기용 상태로 바꾼다(T05 계약).
 * - 200 {user_id, display_name: string | null} → admin
 * - 401 UNAUTHORIZED → unauthenticated(로그인 화면으로)
 * - 403 FORBIDDEN → forbidden(권한 없음 화면)
 * - 그 밖의 응답·네트워크 오류·형식 오류 → unavailable
 * 분기는 HTTP status로 한다. 오류 본문의 message는 화면에 그대로 쓰지 않는다.
 */
/** displayName: DB NULL이면 null(계약 보정 2026-12-11). 화면은 null을 "관리자"로 표시한다. */
export type AdminProfile = { userId: string; displayName: string | null };

export type AdminMeResult =
  | { status: "admin"; admin: AdminProfile }
  | { status: "unauthenticated" }
  | { status: "forbidden" }
  | { status: "unavailable" };

export const ADMIN_ME_PATH = "/api/v1/admin/me";
const TIMEOUT_MS = 8000;

type FetchLike = (input: URL, init: RequestInit) => Promise<Response>;

export async function fetchAdminMe(
  accessToken: string | null,
  options: { apiBaseUrl: URL | null; fetchImpl?: FetchLike },
): Promise<AdminMeResult> {
  if (!accessToken) return { status: "unauthenticated" };
  if (!options.apiBaseUrl) return { status: "unavailable" };

  const fetchImpl = options.fetchImpl ?? fetch;
  let response: Response;
  try {
    response = await fetchImpl(new URL(ADMIN_ME_PATH, options.apiBaseUrl), {
      method: "GET",
      headers: { Accept: "application/json", Authorization: `Bearer ${accessToken}` },
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch {
    return { status: "unavailable" };
  }

  if (response.status === 401) return { status: "unauthenticated" };
  if (response.status === 403) return { status: "forbidden" };
  if (response.status !== 200) return { status: "unavailable" };

  const body: unknown = await response.json().catch(() => null);
  const admin = parseAdminProfile(body);
  return admin ? { status: "admin", admin } : { status: "unavailable" };
}

function parseAdminProfile(body: unknown): AdminProfile | null {
  if (typeof body !== "object" || body === null) return null;
  const { user_id: userId, display_name: displayName } = body as Record<string, unknown>;
  if (typeof userId !== "string" || userId.length === 0) return null;
  if (displayName !== null && typeof displayName !== "string") return null;
  return { userId, displayName };
}

/** 화면 표시 이름. null·빈 문자열·공백뿐이면 "관리자". */
export function adminDisplayName(admin: AdminProfile): string {
  const name = admin.displayName?.trim();
  return name ? name : "관리자";
}
