/**
 * Content-Security-Policy. src/proxy.ts가 요청마다 nonce를 만들어 붙인다.
 * 관리자 화면(/admin/*, T11)과 소비자 화면(T21)은 connect-src·img-src와 wasm 허용만 다르다.
 * - connect-src: 같은 출처 + Supabase Storage 출처 하나(NEXT_PUBLIC_SUPABASE_URL의 origin). 와일드카드 없음.
 *   브라우저가 서명 URL로 Storage에 직접 PUT하기 때문(contract 5.5.2)
 * - script-src: nonce + strict-dynamic(Next.js가 요청 헤더의 CSP에서 nonce를 읽어 자기 스크립트에 붙인다). 개발 서버만 unsafe-eval
 *   소비자는 wasm-unsafe-eval을 더한다(T24 바코드 해독). JS eval은 여전히 막힌다. CSP는 문서 단위라
 *   스캔 주소에만 붙이면 홈에서 화면 전환으로 들어왔을 때 막히므로 소비자 화면 전체에 둔다
 * - img-src blob: 미리보기(object URL), 이미지 바이트는 같은 출처 프록시
 * - style-src unsafe-inline: 진행 막대 등 style 속성
 */
import { storageOriginOf } from "@/lib/admin/collections";

export function buildAdminCsp(options: { nonce: string; supabaseUrl: string | null | undefined; dev: boolean }): string {
  const storage = storageOriginOf(options.supabaseUrl);
  return buildCsp({ ...options, img: ["'self'", "blob:", "data:"], connect: ["'self'", ...(storage ? [storage] : [])] });
}

/** 소비자 화면: 같은 출처만. Supabase 주소도, 미리보기용 blob:도 필요 없다. */
export function buildConsumerCsp(options: { nonce: string; dev: boolean }): string {
  return buildCsp({ ...options, img: ["'self'", "data:"], connect: ["'self'"], wasm: true });
}

function buildCsp(options: { nonce: string; dev: boolean; img: string[]; connect: string[]; wasm?: boolean }): string {
  const directives: [string, ...string[]][] = [
    ["default-src", "'self'"],
    ["script-src", "'self'", `'nonce-${options.nonce}'`, "'strict-dynamic'", ...(options.wasm ? ["'wasm-unsafe-eval'"] : []), ...(options.dev ? ["'unsafe-eval'"] : [])],
    ["style-src", "'self'", "'unsafe-inline'"],
    ["img-src", ...options.img],
    ["font-src", "'self'", "data:"],
    ["connect-src", ...options.connect],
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
