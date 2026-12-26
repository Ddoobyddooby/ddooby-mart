/**
 * 실행 출력에서 비밀값을 가린다. 화면 캡처·trace·영상은 가릴 수 없어 만들지 않고, 실패 원인은 가린 글자 출력으로만 남긴다.
 * 1) 실행 중 만들거나 읽은 값(비밀 목록 파일) 2) 목록에 오르기 전에 출력될 수 있는 형식(토큰, 인증 앱 키, QR)
 */
import { appendFileSync, readFileSync } from "node:fs";

const MASK = "[가림]";
const PATTERNS = [
  /eyJ[\w-]+(?:\.[\w-]*)*/g, // JWT
  /base64-[\w-]{20,}/g, // Supabase 세션 쿠키
  /sb_(?:secret|publishable)_[\w-]+/g,
  /postgres(?:ql)?:\/\/\S+/g,
  /otpauth:\S+/g,
  /data:image\/[^\s"')]+/g, // 등록 QR
  /\b[A-Z2-7]{4}(?: [A-Z2-7]{4}){2,}(?: [A-Z2-7]{1,3})?\b/g, // 네 글자씩 띄어 쓴 인증 앱 키
  /\b[A-Z2-7]{26,}\b/g, // 붙여 쓴 인증 앱 키
];
const SHORT = 8;

export function redact(text: string, secrets: readonly string[]): string {
  let out = text;
  for (const secret of [...secrets].sort((a, b) => b.length - a.length)) {
    if (!secret) continue;
    out = out.replaceAll(secret, MASK);
    // 오류 메시지가 긴 값을 잘라 보여 줄 때도 가린다
    if (secret.length > SHORT) out = out.replace(new RegExp(`${RegExp.escape(secret.slice(0, SHORT))}[^\\s"'\`]*`, "g"), MASK);
  }
  for (const pattern of PATTERNS) out = out.replace(pattern, MASK);
  return out;
}

export function readSecrets(file: string): string[] {
  return readFileSync(file, "utf8").split("\n").filter(Boolean);
}

/** 값을 화면에 넣거나 읽기 전에 부른다. */
export function rememberSecret(file: string, value: string): void {
  appendFileSync(file, `${value}\n`, { mode: 0o600 });
}
