/**
 * 관리자 화면(/admin/*) Content-Security-Policy(T11). src/proxy.ts가 요청마다 nonce를 만들어 붙인다.
 * - connect-src: 같은 출처 + Supabase Storage 출처 하나(NEXT_PUBLIC_SUPABASE_URL의 origin). 와일드카드 없음.
 *   브라우저가 서명 URL로 Storage에 직접 PUT하기 때문(contract 5.5.2)
 * - script-src: nonce + strict-dynamic(Next.js가 요청 헤더의 CSP에서 nonce를 읽어 자기 스크립트에 붙인다). 개발 서버만 unsafe-eval
 * - img-src blob: 미리보기(object URL), 이미지 바이트는 같은 출처 프록시
 * - style-src unsafe-inline: 진행 막대 등 style 속성
 * 소비자 화면은 이번 범위 밖이라 아직 CSP가 없다.
 */
import { storageOriginOf } from "@/lib/admin/collections";

export function buildAdminCsp(options: { nonce: string; supabaseUrl: string | null | undefined; dev: boolean }): string {
  const storage = storageOriginOf(options.supabaseUrl);
  const directives: [string, ...string[]][] = [
    ["default-src", "'self'"],
    ["script-src", "'self'", `'nonce-${options.nonce}'`, "'strict-dynamic'", ...(options.dev ? ["'unsafe-eval'"] : [])],
    ["style-src", "'self'", "'unsafe-inline'"],
    ["img-src", "'self'", "blob:", "data:"],
    ["font-src", "'self'", "data:"],
    ["connect-src", "'self'", ...(storage ? [storage] : [])],
    ["media-src", "'none'"],
    ["object-src", "'none'"],
    ["frame-src", "'none'"],
    ["worker-src", "'self'"],
    ["manifest-src", "'self'"],
    ["base-uri", "'self'"],
    ["form-action", "'self'"],
    ["frame-ancestors", "'none'"],
  ];
  return directives.map((directive) => directive.join(" ")).join("; ");
}

/** 요청마다 새 nonce(128비트, base64). */
export function newNonce(): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return btoa(String.fromCharCode(...bytes));
}
