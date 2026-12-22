/**
 * 운영 조회(T19, contract 5.15)의 순수 규칙: 응답 확인, 금액·한도·달·상태 문구. 필드 이름은 API 그대로(snake_case).
 * 금액은 micro-USD 정수로만 다룬다(1 USD = 1,000,000). 화면에서 반올림하지 않아 작은 비용이 0으로 보이지 않는다.
 */
import type { Schema } from "@ddooby-mart/api-client";

import { isUuid, isValidCursor } from "@/lib/admin/catalog";
import { COLLECTION_STATUSES, COLLECTION_TYPES, type CollectionStatus, type CollectionType } from "@/lib/admin/collections";
import { formatWon } from "@/lib/money";

export type SyncLog = Schema<"SyncLog">;
export type ModelUsage = {
  model: string;
  settled_calls: number;
  pending_calls: number;
  released_calls: number;
  input_tokens: number;
  output_tokens: number;
  used_micro: number;
  reserved_micro: number;
};
export type AiUsage = {
  month: string;
  is_current: boolean;
  budget_micro: number | null;
  reserved_micro: number;
  used_micro: number;
  unknown_micro: number;
  models: ModelUsage[];
  attempts: { total: number; called: number; succeeded: number; failed: number; running: number };
};
export type AttemptLog = {
  id: string;
  collection_id: string;
  collection_type: CollectionType;
  store_name: string;
  collection_status: CollectionStatus;
  is_current: boolean;
  started_at: string;
  finished_at: string | null;
  called: boolean;
  outcome: "PENDING_REVIEW" | "FAILED" | null;
  failure_reason: string | null;
  extraction_model: string | null;
  cost_micro: number | null;
};
export type SourceStatus = { source: SyncLog["source"]; attribution: string; enabled: boolean; last_success: SyncLog | null; last_attempt: SyncLog | null };
export type AttemptPage = { items: AttemptLog[]; next_cursor: string | null };

// ───────────────────────────── 응답 확인 ─────────────────────────────

type Obj = Record<string, unknown>;
const isObj = (v: unknown): v is Obj => typeof v === "object" && v !== null && !Array.isArray(v);
const isText = (v: unknown): v is string => typeof v === "string" && v !== "";
const orNull = (check: (v: unknown) => boolean) => (v: unknown) => v === null || check(v);
/** 금액·건수: 정확히 다룰 수 있는 0 이상의 정수만 */
const isAmount = (v: unknown): v is number => Number.isSafeInteger(v) && (v as number) >= 0;
const isTime = (v: unknown) => typeof v === "string" && !Number.isNaN(Date.parse(v));
const isOneOf = (values: readonly unknown[]) => (v: unknown) => values.includes(v);

const MODEL_COUNTS = ["settled_calls", "pending_calls", "released_calls", "input_tokens", "output_tokens", "used_micro", "reserved_micro"] as const;
const ATTEMPT_COUNTS = ["total", "called", "succeeded", "failed", "running"] as const;

export function parseUsage(raw: unknown): AiUsage | null {
  if (!isObj(raw) || typeof raw.month !== "string" || monthIndex(raw.month) === null || typeof raw.is_current !== "boolean") return null;
  if (!orNull(isAmount)(raw.budget_micro) || ![raw.reserved_micro, raw.used_micro, raw.unknown_micro].every(isAmount)) return null;
  const { models, attempts } = raw;
  if (!Array.isArray(models) || !models.every((m) => isObj(m) && isText(m.model) && MODEL_COUNTS.every((key) => isAmount(m[key])))) return null;
  if (!isObj(attempts) || !ATTEMPT_COUNTS.every((key) => isAmount(attempts[key]))) return null;
  return raw as unknown as AiUsage;
}

/** 목록 응답 공통. 한 행이라도 계약과 다르면 전체를 실패로 본다. */
export function parseCursorPage<T>(raw: unknown, isItem: (v: unknown) => v is T): { items: T[]; next_cursor: string | null } | null {
  if (!isObj(raw) || !Array.isArray(raw.items) || !raw.items.every(isItem)) return null;
  const next = raw.next_cursor ?? null;
  return next === null || isValidCursor(next) ? { items: raw.items, next_cursor: next } : null;
}

function isAttempt(v: unknown): v is AttemptLog {
  return (
    isObj(v) && isUuid(v.id) && isUuid(v.collection_id) && isText(v.store_name) &&
    isOneOf(COLLECTION_TYPES)(v.collection_type) && isOneOf(COLLECTION_STATUSES)(v.collection_status) &&
    typeof v.is_current === "boolean" && typeof v.called === "boolean" &&
    isTime(v.started_at) && orNull(isTime)(v.finished_at) &&
    isOneOf(["PENDING_REVIEW", "FAILED", null])(v.outcome) &&
    orNull(isText)(v.failure_reason) && orNull(isText)(v.extraction_model) && orNull(isAmount)(v.cost_micro)
  );
}
export const parseAttemptPage = (raw: unknown): AttemptPage | null => parseCursorPage(raw, isAttempt);

const SOURCES = ["KAMIS", "KCA"] as const satisfies readonly SyncLog["source"][];
const isSyncLog = (v: unknown) =>
  isObj(v) && isUuid(v.id) && isOneOf(["RUNNING", "SUCCEEDED", "FAILED"])(v.status) && isOneOf(["live", "mock"])(v.origin) &&
  isTime(v.started_at) && orNull(isTime)(v.finished_at) && orNull(isText)(v.observed_on) && orNull(isText)(v.error_code) && orNull(isAmount)(v.item_count);

/** 두 출처가 모두 있어야 한다. 빠진 출처를 조용히 숨기지 않는다. */
export function parseSources(raw: unknown): SourceStatus[] | null {
  if (!isObj(raw) || !Array.isArray(raw.items)) return null;
  const items: unknown[] = raw.items;
  const valid = items.every((v) => isObj(v) && isText(v.attribution) && typeof v.enabled === "boolean" && orNull(isSyncLog)(v.last_success) && orNull(isSyncLog)(v.last_attempt));
  if (!valid || items.length !== SOURCES.length || !SOURCES.every((source) => items.some((v) => isObj(v) && v.source === source))) return null;
  return items as SourceStatus[];
}

// ───────────────────────────── 금액(micro-USD) ─────────────────────────────

const MICRO = 1_000_000;

/** 1234567 → "$1.234567", 5000000 → "$5.00". 반올림하지 않고 소수 둘째 자리 뒤의 0만 뗀다. */
export function formatUsd(micro: number): string {
  const fraction = String(micro % MICRO).padStart(6, "0").replace(/0{1,4}$/, "");
  return `$${formatWon(String(Math.trunc(micro / MICRO))) ?? "0"}.${fraction}`;
}
/** 모르는 비용은 0원이 아니다. */
export const costText = (micro: number | null): string => (micro === null ? "—" : formatUsd(micro));
export const countText = (value: number): string => formatWon(String(value)) ?? "—";

export type BudgetView =
  /** 막대 폭은 한도 대비 %. 둘을 합쳐 100을 넘지 않는다 */
  | { kind: "known"; budget: string; remaining: string; level: "ok" | "full" | "over"; note: string; usedWidth: number; reservedWidth: number }
  | { kind: "unknown"; reason: string };

export function budgetView(usage: Pick<AiUsage, "is_current" | "budget_micro" | "used_micro" | "reserved_micro">): BudgetView {
  const { budget_micro: budget, used_micro: used, reserved_micro: reserved } = usage;
  if (budget === null) {
    return { kind: "unknown", reason: usage.is_current ? "실제 AI 호출이 꺼져 있거나 한도 설정이 없어요." : "그때의 한도는 저장하지 않아요." };
  }
  const spent = used + reserved;
  const left = budget - spent;
  const percent = budget > 0 ? Math.floor((spent * 100) / budget) : 100;
  const width = (value: number) => (budget > 0 ? Math.min(100, (value / budget) * 100) : 0);
  const usedWidth = width(used);
  return {
    kind: "known",
    budget: formatUsd(budget),
    remaining: formatUsd(Math.max(0, left)),
    level: left < 0 ? "over" : left === 0 ? "full" : "ok",
    note:
      left < 0
        ? `한도를 ${formatUsd(-left)} 넘었어요. 이번 달에는 새로 추출할 수 없어요.`
        : left === 0
          ? "한도를 모두 썼어요. 이번 달에는 새로 추출할 수 없어요."
          : spent > 0 && percent === 0
            ? "한도의 1% 미만을 썼어요(예약 포함)."
            : `한도의 ${percent}%를 썼어요(예약 포함).`,
    usedWidth,
    reservedWidth: Math.min(100 - usedWidth, width(reserved)),
  };
}

// ───────────────────────────── 달(KST) ─────────────────────────────

const MIN_MONTH = "2020-01";

/** "2026-12" → 달 순번. 형식이 틀리면 null */
function monthIndex(month: string): number | null {
  const match = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(month);
  return match ? Number(match[1]) * 12 + Number(match[2]) - 1 : null;
}
function shiftMonth(month: string, by: number): string | null {
  const index = monthIndex(month);
  if (index === null) return null;
  const next = index + by;
  return `${String(Math.floor(next / 12)).padStart(4, "0")}-${String((next % 12) + 1).padStart(2, "0")}`;
}

/** 주소의 달. 없거나 잘못됐거나 미래면 undefined(서버가 이번 달로 정한다). */
export function monthParam(value: string | undefined, currentMonth: string): string | undefined {
  return value !== undefined && monthIndex(value) !== null && value >= MIN_MONTH && value < currentMonth ? value : undefined;
}
/** 앞뒤 달. 이번 달이면 다음 달이 없다. */
export function monthNav(month: string, currentMonth: string): { previous: string | null; next: string | null } {
  return { previous: month > MIN_MONTH ? shiftMonth(month, -1) : null, next: month < currentMonth ? shiftMonth(month, 1) : null };
}
export function monthLabel(month: string): string {
  return monthIndex(month) === null ? "확인 불가" : `${Number(month.slice(0, 4))}년 ${Number(month.slice(5))}월`;
}

// ───────────────────────────── 추출 기록 ─────────────────────────────

export type AttemptState = "succeeded" | "failed" | "running" | "unknown";
export const ATTEMPT_STATE_LABELS: Record<AttemptState, string> = { succeeded: "추출 성공", failed: "추출 실패", running: "처리 중", unknown: "결과 불명" };

/** 끝나지 않은 시도라도 지금 처리 중인 수집의 현재 시도가 아니면 결과를 알 수 없다. */
export function attemptState(attempt: Pick<AttemptLog, "outcome" | "is_current" | "collection_status">): AttemptState {
  if (attempt.outcome === "FAILED") return "failed";
  if (attempt.outcome === "PENDING_REVIEW") return "succeeded";
  return attempt.is_current && attempt.collection_status === "PROCESSING" ? "running" : "unknown";
}

// ───────────────────────────── 공공데이터 ─────────────────────────────

export const SOURCE_LABELS: Record<SyncLog["source"], string> = { KAMIS: "KAMIS", KCA: "참가격(KCA)" };

const SYNC_ERRORS: Record<string, string> = {
  timeout: "응답이 제시간에 오지 않았어요.",
  network_error: "공공데이터 서버에 연결하지 못했어요.",
  auth_error: "인증에 실패했어요. 서버의 키와 이용 승인을 확인해 주세요.",
  rate_limit: "호출 한도에 걸렸어요.",
  upstream_error: "공공데이터 서버에 오류가 있었어요.",
  invalid_response: "응답 형식이 예상과 달라 저장하지 않았어요.",
  empty_response: "받은 자료가 비어 있었어요.",
  save_failed: "받은 자료를 저장하지 못했어요.",
  expired: "10분 안에 끝나지 않아 중단했어요.",
};
export type SyncState = { kind: "succeeded" | "failed" | "running" | "stalled"; label: string; detail: string | null };
const STALE_MS = 10 * 60 * 1000;

/** 조회는 만료 처리를 하지 않으므로(contract 5.15) 10분이 지난 '수집 중'은 멈춘 것으로 알린다. */
export function syncState(log: Pick<SyncLog, "status" | "error_code" | "started_at">, now: number): SyncState {
  if (log.status === "SUCCEEDED") return { kind: "succeeded", label: "성공", detail: null };
  if (log.status === "FAILED") {
    const known = log.error_code !== null && Object.hasOwn(SYNC_ERRORS, log.error_code) ? SYNC_ERRORS[log.error_code]! : null;
    return { kind: "failed", label: "실패", detail: known ?? "실패 이유를 확인할 수 없어요." };
  }
  return now - Date.parse(log.started_at) > STALE_MS
    ? { kind: "stalled", label: "끝나지 않음", detail: "시작한 지 10분이 지났어요. 다음 수집 때 실패로 정리돼요." }
    : { kind: "running", label: "수집 중", detail: null };
}
