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

const stepOf = (time: number) => Math.floor(time / STEP_MS);
const usedStep = new Map<string, number>();

/** Auth의 시계가 이만큼 늦어도 된다. macOS의 Docker 시계는 호스트보다 1초 가까이 늦곤 한다 */
const CLOCK_LAG_MS = 2_000;

/**
 * 아직 내지 않은 숫자. 같은 숫자를 두 번 받아 주는 Auth 동작에 기대지 않는다.
 * 지금 구간을 이미 썼으면 다음 구간의 숫자를 낸다. Auth가 앞뒤 한 칸(30초)을 받아 주므로 대개 기다리지 않는다.
 * 앞선 숫자는 바로 앞 구간이 시작되고 CLOCK_LAG_MS가 지난 뒤에만 낸다(30초 안의 세 번째 로그인은 그때까지 기다린다).
 */
export async function freshCode(secret: string, now = Date.now): Promise<string> {
  const step = Math.max(stepOf(now()), (usedStep.get(secret) ?? 0) + 1);
  usedStep.set(secret, step);
  while (stepOf(now()) < step && now() < (step - 1) * STEP_MS + CLOCK_LAG_MS) await new Promise((done) => setTimeout(done, 100));
  return totpAt(secret, step * STEP_MS);
}

/** 앞뒤 몇 분 안에는 맞을 수 없는 숫자. 아무 숫자나 쓰면 드물게 맞아 버린다. */
export function wrongCode(secret: string, time = Date.now()): string {
  const near = new Set(Array.from({ length: 21 }, (_, i) => totpAt(secret, time + (i - 10) * STEP_MS)));
  for (let n = 0; ; n++) {
    const code = String(n).padStart(6, "0");
    if (!near.has(code)) return code;
  }
}
