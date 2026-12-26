/** 인증 앱 대신 숫자를 계산한다(RFC 6238, SHA-1, 30초, 6자리). */
import { createHmac } from "node:crypto";

const STEP_MS = 30_000;
const ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";

function decodeBase32(secret: string): Buffer {
  let bits = "";
  for (const char of secret.replace(/[\s=]/g, "")) {
    const value = ALPHABET.indexOf(char);
    if (value < 0) throw new Error("인증 앱 키 형식이 아닙니다");
    bits += value.toString(2).padStart(5, "0");
  }
  return Buffer.from((bits.match(/.{8}/g) ?? []).map((byte) => Number.parseInt(byte, 2)));
}

export function totpAt(secret: string, time: number): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(time / STEP_MS)));
  const digest = createHmac("sha1", decodeBase32(secret)).update(counter).digest();
  const offset = digest.readUInt8(digest.length - 1) & 0xf;
  return String((digest.readUInt32BE(offset) & 0x7fff_ffff) % 1_000_000).padStart(6, "0");
}

/** 지금 숫자. Auth가 앞뒤 한 칸(30초)을 받아 주므로 입력하는 사이 숫자가 바뀌어도 통과한다. */
export const currentCode = (secret: string) => totpAt(secret, Date.now());

/** 앞뒤 몇 분 안에는 맞을 수 없는 숫자. 아무 숫자나 쓰면 드물게 맞아 버린다. */
export function wrongCode(secret: string, time = Date.now()): string {
  const near = new Set(Array.from({ length: 21 }, (_, i) => totpAt(secret, time + (i - 10) * STEP_MS)));
  for (let n = 0; ; n++) {
    const code = String(n).padStart(6, "0");
    if (!near.has(code)) return code;
  }
}
