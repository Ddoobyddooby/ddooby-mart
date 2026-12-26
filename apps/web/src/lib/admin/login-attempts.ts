/**
 * 로그인 시도 제한(contract 5.21). 서버 액션에서만 부른다. 키·이메일·IP·숫자는 로그에 남기지 않는다.
 * 순서가 규칙이다: 시도를 먼저 기록하고, 기록하지 못하면 비밀번호나 숫자를 확인하지 않는다.
 */
import { isIP } from "node:net";

export type AttemptPurpose = "PASSWORD" | "TOTP";
/** wrong: 틀렸다. undecided: Auth 장애나 한도 때문에 맞는지 알 수 없다 */
export type Verdict = "ok" | "wrong" | "undecided";
export type GuardedResult = { kind: Verdict } | { kind: "blocked"; seconds: number } | { kind: "unavailable" };

export type AttemptDeps = { apiBaseUrl: URL | null; key: string | null; fetchImpl?: (input: URL, init: RequestInit) => Promise<Response> };
type AttemptInput = { purpose: AttemptPurpose; email: string; clientIp: string | null };

const PATH = "/api/v1/internal/login-attempts";
const TIMEOUT_MS = 5_000;
const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

/** 설정한 헤더 하나만 읽는다. 여러 주소가 이어진 값(X-Forwarded-For 목록)이나 다른 형식이면 null */
export function clientIpFrom(headers: Headers, headerName: string | undefined): string | null {
  if (!headerName || !/^[A-Za-z0-9-]+$/.test(headerName)) return null;
  const value = headers.get(headerName)?.trim() ?? "";
  return isIP(value) !== 0 && !value.includes("%") ? value : null;
}

function post(path: string, body: object | null, { apiBaseUrl, key, fetchImpl = fetch }: AttemptDeps): Promise<Response> {
  if (!apiBaseUrl || !key) throw new Error("not configured");
  return fetchImpl(new URL(path, apiBaseUrl), {
    method: "POST",
    headers: { accept: "application/json", "x-internal-key": key, ...(body ? { "content-type": "application/json" } : null) },
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
    redirect: "manual",
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
}

/** 시도를 기록한 뒤에만 `check`를 부른다. 맞았거나 판정하지 못했으면 그 기록을 지운다. */
export async function guardAttempt(input: AttemptInput, check: () => Promise<Verdict>, deps: AttemptDeps): Promise<GuardedResult> {
  let attemptId: string;
  try {
    const response = await post(PATH, { purpose: input.purpose, email: input.email, client_ip: input.clientIp }, deps);
    const answer = response.status === 200 ? ((await response.json()) as Record<string, unknown> | null) : null;
    if (answer?.allowed === false && Number.isInteger(answer.retry_after_seconds)) return { kind: "blocked", seconds: answer.retry_after_seconds as number };
    if (answer?.allowed !== true || typeof answer.attempt_id !== "string" || !UUID.test(answer.attempt_id)) return { kind: "unavailable" };
    attemptId = answer.attempt_id;
  } catch {
    return { kind: "unavailable" };
  }

  const kind = await check().catch((): Verdict => "undecided");
  if (kind !== "wrong") {
    // 지우지 못해도 결과는 그대로다. 기록은 15분 뒤 저절로 빠진다
    await Promise.resolve()
      .then(() => post(`${PATH}/${attemptId}/release`, null, deps))
      .catch(() => undefined);
  }
  return { kind };
}

/** Supabase Auth의 답. 한도 초과·서버 오류·연결 실패는 맞는지 틀린지 말해 주지 않는다. */
export function verdictOf(error: { status?: number } | null): Verdict {
  if (!error) return "ok";
  const { status } = error;
  return status === undefined || status < 400 || status === 429 || status >= 500 ? "undecided" : "wrong";
}

export const UNAVAILABLE = "지금은 로그인할 수 없어요. 잠시 후 다시 시도해 주세요.";

/** 확인하지 못한 결과의 안내. `wrong`은 틀렸을 때의 문구 */
export function failureText(result: Exclude<GuardedResult, { kind: "ok" }>, wrong: string): string {
  if (result.kind === "wrong") return wrong;
  if (result.kind === "blocked") return `여러 번 틀려 잠시 막았어요. ${Math.max(1, Math.ceil(result.seconds / 60))}분 뒤에 다시 시도해 주세요.`;
  return UNAVAILABLE;
}
