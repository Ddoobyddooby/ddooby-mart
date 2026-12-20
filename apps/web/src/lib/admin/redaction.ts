/**
 * 영수증 가리기(T12, contract 5.6) — 화면 공통 순수 함수.
 * - 가림 상태 문구, "AI 전송 준비 n/m장", 저장 본문, 오류 분류
 * - 상자 좌표·이미지 내용은 로그·URL·localStorage에 남기지 않는다
 */
import type { ApiErrorBody } from "@/lib/admin/api";
import type { AdminCollection, AdminCollectionImage, CollectionType, Redaction, RedactionRequest } from "@/lib/admin/collections-types";
import { clampBox, MAX_BOXES, sameBoxes, type Box } from "@/lib/admin/redaction-geometry";

// ───────────────────────────── 응답 파싱 ─────────────────────────────

const isRecord = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);

export function parseRedaction(raw: unknown): Redaction | null {
  if (!isRecord(raw) || typeof raw.id !== "string" || typeof raw.no_pii_confirmed !== "boolean" || typeof raw.redacted_at !== "string") return null;
  if (raw.redacted_by_name != null && typeof raw.redacted_by_name !== "string") return null;
  if (!Array.isArray(raw.boxes)) return null;
  const boxes: Box[] = [];
  for (const item of raw.boxes) {
    if (!isRecord(item)) return null;
    const { x, y, width, height } = item;
    if (![x, y, width, height].every((v) => typeof v === "number" && Number.isFinite(v))) return null;
    boxes.push({ x: x as number, y: y as number, width: width as number, height: height as number });
  }
  return { id: raw.id, boxes, no_pii_confirmed: raw.no_pii_confirmed, redacted_at: raw.redacted_at, redacted_by_name: (raw.redacted_by_name as string | null | undefined) ?? null };
}

// ───────────────────────────── 상태 문구 ─────────────────────────────

/** 이미지 카드의 가림 상태. 색만이 아니라 글자로도 구분한다. */
export type RedactionStatus = "needed" | "done" | "no_pii" | "optional" | "applied";

export function redactionStatus(collectionType: CollectionType, image: Pick<AdminCollectionImage, "redaction">): RedactionStatus {
  const redaction = image.redaction ?? null;
  if (collectionType === "RECEIPT") {
    if (!redaction) return "needed";
    return redaction.no_pii_confirmed ? "no_pii" : "done";
  }
  return redaction ? "applied" : "optional";
}

export const REDACTION_STATUS_LABELS: Record<RedactionStatus, string> = {
  needed: "가림 필요",
  done: "가림 완료",
  no_pii: "가릴 정보 없음 확인",
  optional: "가림 없음(선택)",
  applied: "가림 적용",
};

/** 이 이미지가 AI 전송 준비됐는지(표시용). 판정은 서버(ai_ready)가 한다. */
export function imageAiReady(image: Pick<AdminCollectionImage, "ai_ready">): boolean {
  return image.ai_ready;
}

/** "AI 전송 준비 n/m장" — 확인된 사진 기준. 실제 전송은 T13. */
export function aiReadyCount(collection: AdminCollection): { ready: number; total: number } {
  const images = (collection.images ?? []).filter((image) => image.status === "VERIFIED");
  return { ready: images.filter((image) => imageAiReady(image)).length, total: images.length };
}

/** 화면 안내 문구(사용자 결정 2026-12-19). 가릴 것과 남길 것. */
export const REDACTION_GUIDE = {
  hide: "카드번호(일부만 보여도)·승인번호·할부·회원/포인트 번호와 잔액·구매자 이름/전화·영수증 바코드/거래번호",
  keep: "마트 이름·사업자번호·주소·전화, 구매 일시, 품목, 가격",
} as const;

// ───────────────────────────── 저장 본문 ─────────────────────────────

export type RedactionPutBody = RedactionRequest;

export type DraftCheck = { ok: true; body: RedactionPutBody } | { ok: false; problem: "need_confirm" | "too_many" | "invalid_box" };

/**
 * 저장할 본문을 만든다.
 * - 상자가 있으면 no_pii_confirmed는 항상 false(있는데 true면 서버가 422)
 * - 상자 0개는 "가릴 정보 없음" 확인이 켜져 있어야 저장할 수 있다
 * - 좌표는 0~1 경계 안으로 자른다(서버는 합이 1을 1e-9까지만 넘는 것을 받는다)
 */
export function buildPutBody(boxes: readonly Box[], noPiiConfirmed: boolean, baseRedactionId: string | null): DraftCheck {
  const clamped: Box[] = [];
  for (const box of boxes) {
    const next = clampBox(box);
    if (next === null) return { ok: false, problem: "invalid_box" };
    clamped.push(next);
  }
  if (clamped.length > MAX_BOXES) return { ok: false, problem: "too_many" };
  if (clamped.length === 0 && !noPiiConfirmed) return { ok: false, problem: "need_confirm" };
  return { ok: true, body: { boxes: clamped, no_pii_confirmed: clamped.length === 0, base_redaction_id: baseRedactionId } };
}

/** 저장 안 한 변경이 있는지(서버에 있는 상태와 화면의 상자·확인 체크 비교). */
export function isDirty(boxes: readonly Box[], noPiiConfirmed: boolean, saved: Redaction | null): boolean {
  if (!saved) return boxes.length > 0 || noPiiConfirmed;
  return !sameBoxes(boxes, saved.boxes) || (boxes.length === 0 && noPiiConfirmed !== saved.no_pii_confirmed);
}

// ───────────────────────────── 오류 분류 ─────────────────────────────

export type RedactionFailure =
  | { kind: "conflict"; message: string } // 409 redaction_mismatch — 자동 재시도·덮어쓰기 금지
  | { kind: "not_redactable"; message: string }
  | { kind: "busy"; message: string } // 503 VERIFY_BUSY — Retry-After 안내, 사용자가 다시 시도
  | { kind: "retry"; message: string } // 409 retry
  | { kind: "invalid"; message: string } // 422
  | { kind: "unavailable"; message: string } // 503: 서버가 DB를 바꾸지 않았다고 알린 경우
  | { kind: "uncertain"; message: string } // 연결 끊김·알 수 없는 오류: 저장됐는지 알 수 없다(다시 불러와 확인)
  | { kind: "unknown"; message: string };

export const CONFLICT_MESSAGE =
  "다른 화면에서 이 사진의 가림이 바뀌었어요. 지금 상태를 다시 불러온 뒤 필요하면 다시 그려 주세요. (방금 저장한 응답이 오지 않은 경우에도 이 안내가 나오고, 다시 불러오면 저장된 결과가 있을 수 있어요.)";

export function classifyRedactionFailure(status: number | null, error: ApiErrorBody | null): RedactionFailure {
  const type = error?.details[0]?.type ?? null; // collections.ts의 errorType과 같다(순환 import 방지로 복제)
  if (status === 409 && type === "redaction_mismatch") return { kind: "conflict", message: CONFLICT_MESSAGE };
  if (status === 409 && type === "not_redactable") return { kind: "not_redactable", message: "지금은 이 사진을 가릴 수 없어요. 수집이 '올림 완료' 상태이고 사진이 확인된 경우에만 가릴 수 있어요." };
  if (status === 409 && type === "retry") return { kind: "retry", message: "다른 요청과 겹쳤어요. 잠시 뒤 다시 눌러 주세요." };
  if (status === 422 && type === "no_pii_not_confirmed") return { kind: "invalid", message: "상자가 없으면 '가릴 정보가 없음을 확인했어요'를 켜야 저장할 수 있어요." };
  if (status === 422 && type === "no_pii_with_boxes") return { kind: "invalid", message: "상자가 있는데 '가릴 정보 없음'이 켜져 있어요. 확인을 끄고 다시 저장해 주세요." };
  if (status === 422 && type === "box_out_of_bounds") return { kind: "invalid", message: "사진 밖으로 나간 상자가 있어요. 상자를 지우고 다시 그려 주세요." };
  if (status === 422) return { kind: "invalid", message: "저장할 수 없는 값이에요. 상자는 50개까지예요." };
  if (status === 503 && error?.code === "VERIFY_BUSY") return { kind: "busy", message: "사진을 처리하는 차례가 밀려 있어요. 5초쯤 뒤에 다시 눌러 주세요." };
  // 서버가 DB를 바꾸지 않았다고 계약한 503만 "저장되지 않음"으로 안내한다(STORAGE_UNAVAILABLE, contract 5.6.4).
  // 프록시가 만든 503 SERVICE_UNAVAILABLE(헤더 시간 초과·연결 단절)이나 DATABASE_UNAVAILABLE은 API가 이미 처리했을 수 있다
  if (status === 503 && error?.code === "STORAGE_UNAVAILABLE") return { kind: "unavailable", message: "지금은 저장을 마치지 못했어요(저장되지 않았어요). 잠시 뒤 다시 시도해 주세요." };
  if (status !== null && status >= 400 && status < 500) return { kind: "unknown", message: "저장하지 못했어요. 화면을 새로 고친 뒤 다시 시도해 주세요." };
  // 응답을 받지 못했거나 알 수 없는 오류: 저장이 됐는지 알 수 없다. 실패라고 단정하지 않고 확인하게 한다
  return { kind: "uncertain", message: "저장 결과를 알 수 없어요(저장됐을 수도 있어요). ‘현재 상태 다시 불러오기’로 확인한 뒤 필요하면 다시 그려 주세요." };
}

export const DELETE_CONFIRM_RECEIPT = "가림을 해제하면 이 영수증은 다시 '가림 필요' 상태가 되어 AI로 보낼 수 없어요.";
