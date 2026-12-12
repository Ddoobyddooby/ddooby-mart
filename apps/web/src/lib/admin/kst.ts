/**
 * KST(UTC+9, 일광 절약 없음) 날짜·시각 변환과 표시(T08 공통 계약 A).
 *
 * - API 입력은 RFC3339 오프셋 필수다. 웹은 날짜 입력을 KST 경계 시각으로 바꿔 보낸다.
 *   시작일 → 그날 00:00+09:00, "마지막 날(포함)" → 다음 날 00:00+09:00(SPEC 6절: 시작 포함·종료 제외).
 * - 응답 시각은 UTC ISO 문자열이다. 화면에는 KST로 보여 준다.
 * - 날짜 계산은 달력 날짜(연·월·일)만 다룬다. 금액 산술은 없다.
 */

const KST_OFFSET_MS = 9 * 60 * 60 * 1000;
const DATE = /^(\d{4})-(\d{2})-(\d{2})$/;
const LOCAL_DATETIME = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/;
export const KST_SUFFIX = "+09:00";

type Ymd = { year: number; month: number; day: number };

function parseDate(value: string): Ymd | null {
  const match = DATE.exec(value);
  if (!match) return null;
  const [year, month, day] = [Number(match[1]), Number(match[2]), Number(match[3])];
  const probe = new Date(Date.UTC(year, month - 1, day));
  if (probe.getUTCFullYear() !== year || probe.getUTCMonth() !== month - 1 || probe.getUTCDate() !== day) return null;
  return { year, month, day };
}

const pad = (value: number, width = 2) => String(value).padStart(width, "0");
const ymdString = (date: Date) => `${pad(date.getUTCFullYear(), 4)}-${pad(date.getUTCMonth() + 1)}-${pad(date.getUTCDate())}`;

/** "YYYY-MM-DD"가 실제 있는 날짜인지(2월 30일 등 거부). */
export function isValidDate(value: unknown): value is string {
  return typeof value === "string" && parseDate(value) !== null;
}

/** 시작일 → 그날 00:00 KST. 형식이 틀리면 null. */
export function kstStartOf(date: string): string | null {
  return parseDate(date) ? `${date}T00:00:00${KST_SUFFIX}` : null;
}

/** "마지막 날(포함)" → 다음 날 00:00 KST(종료 제외 경계). 예: 13일까지 → 14일 00:00+09:00. 형식이 틀리면 null. */
export function kstEndAfterLastDay(date: string): string | null {
  const ymd = parseDate(date);
  if (!ymd) return null;
  const next = new Date(Date.UTC(ymd.year, ymd.month - 1, ymd.day + 1));
  return `${ymdString(next)}T00:00:00${KST_SUFFIX}`;
}

function toKstDate(iso: string): Date | null {
  if (typeof iso !== "string" || iso.length > 40) return null;
  const time = Date.parse(iso);
  if (Number.isNaN(time)) return null;
  // KST 벽시계 값을 UTC 필드로 읽기 위해 9시간을 더한 Date(표시 전용)
  return new Date(time + KST_OFFSET_MS);
}

/** 시각(ISO) → KST 날짜 "YYYY-MM-DD". */
export function kstDateOf(iso: string): string | null {
  const kst = toKstDate(iso);
  return kst ? ymdString(kst) : null;
}

function isKstMidnight(kst: Date): boolean {
  return kst.getUTCHours() === 0 && kst.getUTCMinutes() === 0 && kst.getUTCSeconds() === 0 && kst.getUTCMilliseconds() === 0;
}

/**
 * 종료 시각(제외) → "마지막 날(포함)" 날짜. KST 자정이면 그 전날, 자정이 아니면(시각까지 정한 종료) null.
 * 정정 폼을 원본 값으로 채울 때 쓴다.
 */
/**
 * 소수초가 모두 0인지. JS Date는 밀리초 아래(마이크로초)를 버리므로 원본 문자열로 따로 본다(T08 리뷰 S3-R1).
 * 예: "…T15:00:00.000001Z"는 Date로는 자정이지만 실제로는 자정이 아니다.
 */
function wholeSeconds(iso: string): boolean {
  const fraction = /T\d{2}:\d{2}:\d{2}\.(\d+)/.exec(iso)?.[1];
  return fraction === undefined || /^0+$/.test(fraction);
}
export function lastDayOf(untilIso: string): string | null {
  const kst = toKstDate(untilIso);
  if (!kst || !isKstMidnight(kst) || !wholeSeconds(untilIso)) return null;
  return ymdString(new Date(Date.UTC(kst.getUTCFullYear(), kst.getUTCMonth(), kst.getUTCDate() - 1)));
}

/** 시작 시각 → 시작일. KST 자정이 아니면 null. */
export function startDayOf(fromIso: string): string | null {
  const kst = toKstDate(fromIso);
  return kst && isKstMidnight(kst) && wholeSeconds(fromIso) ? ymdString(kst) : null;
}

/** datetime-local 입력값 "YYYY-MM-DDTHH:mm"(KST로 읽음) → "YYYY-MM-DDTHH:mm:00+09:00". 형식이 틀리면 null. */
export function kstLocalToOffset(value: string): string | null {
  const match = LOCAL_DATETIME.exec(value);
  if (!match || !parseDate(`${match[1]}-${match[2]}-${match[3]}`)) return null;
  if (Number(match[4]) > 23 || Number(match[5]) > 59) return null;
  return `${value}:00${KST_SUFFIX}`;
}

/** 지금(또는 주어진 시각)을 datetime-local 값 "YYYY-MM-DDTHH:mm"(KST)으로. */
export function kstLocalNow(now: Date = new Date()): string {
  const kst = new Date(now.getTime() + KST_OFFSET_MS);
  return `${ymdString(kst)}T${pad(kst.getUTCHours())}:${pad(kst.getUTCMinutes())}`;
}

/** 시각(ISO) → datetime-local 값(KST). 정정 폼 채우기용. */
export function kstLocalOf(iso: string): string | null {
  const kst = toKstDate(iso);
  return kst ? `${ymdString(kst)}T${pad(kst.getUTCHours())}:${pad(kst.getUTCMinutes())}` : null;
}

// ───────────────────────────── 표시 ─────────────────────────────

/** "2026-12-13" → "2026년 12월 13일". 형식이 틀리면 null. */
export function formatKstDay(date: string): string | null {
  const ymd = parseDate(date);
  return ymd ? `${ymd.year}년 ${ymd.month}월 ${ymd.day}일` : null;
}

/** 시각(ISO) → "2026년 12월 12일 14:05"(KST). 형식이 틀리면 null. */
export function formatKstDateTime(iso: string): string | null {
  const kst = toKstDate(iso);
  if (!kst) return null;
  return `${kst.getUTCFullYear()}년 ${kst.getUTCMonth() + 1}월 ${kst.getUTCDate()}일 ${pad(kst.getUTCHours())}:${pad(kst.getUTCMinutes())}`;
}

function describeStart(iso: string): string | null {
  const day = startDayOf(iso);
  return day ? formatKstDay(day) : formatKstDateTime(iso);
}

function describeEnd(iso: string): string | null {
  const day = lastDayOf(iso);
  return day ? `${formatKstDay(day)}까지` : `${formatKstDateTime(iso)} 전까지`;
}

/**
 * 기간 요약(시작 포함·종료 제외 → "마지막 날까지"). 예: "2026년 12월 1일부터 2026년 12월 13일까지".
 * 둘 다 없으면 "기간 모름". 한쪽만 있으면 "시작일 미상"·"종료일 미상"을 붙인다.
 */
export function formatPeriod(from: string | null, until: string | null): string {
  if (!from && !until) return "기간 모름";
  const start = from ? describeStart(from) : null;
  const end = until ? describeEnd(until) : null;
  if (from && !start) return "기간 확인 불가";
  if (until && !end) return "기간 확인 불가";
  return `${start ? `${start}부터` : "시작일 미상"} ~ ${end ?? "종료일 미상"}`;
}
