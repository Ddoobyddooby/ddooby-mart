/** 인증 앱(TOTP) 화면의 값과 규칙(T05-F). 비밀 키는 화면의 상태로만 다루고 주소·저장소·로그에 남기지 않는다. */

/** 쓰던 앱 하나와 예비 하나 */
export const MAX_APPS = 2;
export const APP_NAME_MAX = 30;
export const ADMIN_SECURITY = "/admin/security";

export type AuthApp = { id: string; name: string; createdAt: string };
export type NewApp = { factorId: string; qr: string; secret: string };
type Factor = { id: string; status: string; factor_type: string; friendly_name?: string; created_at: string };

/** 등록을 마친 앱, 먼저 등록한 순서 */
export const verifiedApps = (factors: readonly Factor[]): AuthApp[] =>
  factors
    .filter((f) => f.factor_type === "totp" && f.status === "verified")
    .map((f) => ({ id: f.id, name: f.friendly_name?.trim() || "이름 없는 앱", createdAt: f.created_at }))
    .sort((a, b) => a.createdAt.localeCompare(b.createdAt));

/** 등록하다 만 것 */
export const unfinishedIds = (factors: readonly Factor[]) => factors.filter((f) => f.factor_type === "totp" && f.status !== "verified").map((f) => f.id);

/** "123 456"이나 전각 숫자도 받는다. 숫자 6자리가 아니면 null(시도로 세지 않는다) */
export function readCode(value: unknown): string | null {
  const code = typeof value === "string" ? value.normalize("NFKC").replace(/\s/g, "") : "";
  return /^[0-9]{6}$/.test(code) ? code : null;
}

/** 앱 이름. 비었거나 길면 null */
export function readAppName(value: unknown): string | null {
  const name = typeof value === "string" ? value.normalize("NFC").trim() : "";
  return name && name.length <= APP_NAME_MAX ? name : null;
}

/** Supabase가 준 SVG는 그대로 이어 붙인 주소라 `#`에서 잘릴 수 있다. 다시 인코딩한다. */
export function qrSource(qrCode: string): string {
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(qrCode.replace(/^data:image\/svg\+xml;utf-8,/, ""))}`;
}

/** 직접 입력하기 쉽게 네 글자씩 띄운다 */
export const spacedSecret = (secret: string) => secret.replace(/(.{4})(?=.)/g, "$1 ");
