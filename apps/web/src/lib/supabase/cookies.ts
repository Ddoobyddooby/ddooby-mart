import type { CookieOptionsWithName } from "@supabase/ssr";

/**
 * 세션 쿠키 설정. 웹은 브라우저용 Supabase 클라이언트를 쓰지 않으므로(로그인·로그아웃은 서버 액션)
 * 쿠키를 httpOnly로 둬 스크립트가 토큰을 읽지 못하게 한다.
 */
export const SESSION_COOKIE_OPTIONS: CookieOptionsWithName = {
  path: "/",
  sameSite: "lax",
  httpOnly: true,
  secure: process.env.NODE_ENV === "production",
};
