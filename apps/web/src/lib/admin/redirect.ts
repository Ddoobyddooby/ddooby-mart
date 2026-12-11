/** 관리자 로그인 뒤 돌아갈 경로. 내부 /admin 경로만 허용한다(오픈 리다이렉트 금지). */
export const ADMIN_HOME = "/admin";
export const ADMIN_LOGIN = "/admin/login";

const MAX_NEXT_LENGTH = 512;
const BASE = "http://admin.invalid";

/**
 * 사용자가 준 next 값을 검사해 안전한 내부 경로를 돌려준다. 조건에 맞지 않으면 /admin.
 * 거부: 절대 URL·스킴, //·\ 로 시작하는 경로, 퍼센트 인코딩한 / \ . , 제어 문자, /admin 밖 경로,
 * . / .. 세그먼트, 로그인 화면 자신(반복 이동 방지).
 */
export function safeAdminNext(value: unknown): string {
  if (typeof value !== "string" || value.length === 0 || value.length > MAX_NEXT_LENGTH) return ADMIN_HOME;
  if (!value.startsWith("/")) return ADMIN_HOME;
  // 제어 문자·공백·백슬래시는 브라우저마다 다르게 해석된다
  if (/[\u0000- \u007f\\]/.test(value)) return ADMIN_HOME;
  if (value.includes("//")) return ADMIN_HOME;
  if (/%(2f|5c|2e|00)/i.test(value)) return ADMIN_HOME;

  let parsed: URL;
  try {
    parsed = new URL(value, BASE);
  } catch {
    return ADMIN_HOME;
  }
  if (parsed.origin !== BASE) return ADMIN_HOME;

  const pathOnly = value.split(/[?#]/, 1)[0] ?? "";
  // URL 정규화로 경로가 바뀌었다면(. ..) 거부한다
  if (parsed.pathname !== pathOnly) return ADMIN_HOME;
  if (!/^\/admin(\/|$)/.test(pathOnly)) return ADMIN_HOME;
  if (pathOnly === ADMIN_LOGIN || pathOnly.startsWith(`${ADMIN_LOGIN}/`)) return ADMIN_HOME;

  return `${parsed.pathname}${parsed.search}${parsed.hash}`;
}

/** 로그인 화면 주소. 기본 경로면 next를 붙이지 않는다. */
export function adminLoginHref(next: string): string {
  const safe = safeAdminNext(next);
  return safe === ADMIN_HOME ? ADMIN_LOGIN : `${ADMIN_LOGIN}?next=${encodeURIComponent(safe)}`;
}
