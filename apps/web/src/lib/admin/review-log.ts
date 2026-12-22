/** 검수 이력(T19, contract 5.15)의 응답 확인과 한국어 표시. 바뀐 값은 DB가 남긴 열 이름·값 그대로 온다. */
import { isUuid } from "@/lib/admin/catalog";
import { COLLECTION_STATUS_LABELS } from "@/lib/admin/collections";
import { parseCursorPage } from "@/lib/admin/operations";
import { PRICE_TYPE_LABELS } from "@/lib/admin/prices";
import { QUANTITY_UNIT_LABELS } from "@/lib/admin/products";
import { FIELD_LABELS, ITEM_FIELDS, type ItemField } from "@/lib/admin/review";
import { formatWon } from "@/lib/money";

const ACTION_LABELS = {
  EDIT: "값 수정",
  SELECT_PRODUCT: "상품 확정",
  HOLD: "보류",
  REJECT: "반려",
  APPROVE: "승인",
  REOPEN: "검수 대기로 되돌림",
  COLLECTION_REJECT: "수집 반려",
  COLLECTION_COMPLETE: "검수 완료",
} as const;

export type ReviewLog = {
  id: string;
  seq: number;
  item_id: string | null;
  item_no: number | null;
  item_name: string | null;
  admin_name: string | null;
  action: string;
  before_values: Record<string, unknown>;
  after_values: Record<string, unknown>;
  /** 전/후 값에 나온 상품 id의 현재 이름 */
  product_names: Record<string, string | null>;
  created_at: string;
};
export type ReviewLogPage = { items: ReviewLog[]; next_cursor: string | null };

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
const textOrNull = (v: unknown) => v === null || typeof v === "string";

function isLog(v: unknown): v is ReviewLog {
  return (
    isObj(v) && isUuid(v.id) && Number.isSafeInteger(v.seq) && (v.item_id === null || isUuid(v.item_id)) &&
    (v.item_no === null || Number.isInteger(v.item_no)) && textOrNull(v.item_name) && textOrNull(v.admin_name) &&
    typeof v.action === "string" && isObj(v.before_values) && isObj(v.after_values) &&
    isObj(v.product_names) && Object.values(v.product_names).every(textOrNull) &&
    typeof v.created_at === "string" && !Number.isNaN(Date.parse(v.created_at))
  );
}
export const parseReviewLogPage = (raw: unknown): ReviewLogPage | null => parseCursorPage(raw, isLog);

export const actionText = (action: string): string => (Object.hasOwn(ACTION_LABELS, action) ? ACTION_LABELS[action as keyof typeof ACTION_LABELS] : "알 수 없는 작업");

export function targetText(log: Pick<ReviewLog, "item_id" | "item_no" | "item_name">): string {
  if (log.item_id === null) return "수집 전체";
  return `${log.item_no ?? "?"}번 ${log.item_name?.trim() || "이름 없는 품목"}`;
}

const ITEM_STATUS_LABELS = { PENDING_REVIEW: "검수 대기", HELD: "보류", REJECTED: "반려", APPROVED: "승인" } as const;
const lookup = (labels: Record<string, string>, value: string) => (Object.hasOwn(labels, value) ? labels[value]! : value);

const EXTRA_LABELS: Record<string, string> = { matched_product_id: "확정 상품", status: "상태", uncertain_fields: "AI 불확실 표시" };
/** 화면의 칸 순서. 모르는 열은 맨 뒤에 온다 */
const ORDER = ["status", "matched_product_id", ...ITEM_FIELDS, "uncertain_fields"];

function valueText(key: string, value: unknown, log: Pick<ReviewLog, "item_id" | "product_names">): string {
  if (value === null || value === undefined || value === "") return "없음";
  if (key === "uncertain_fields" && Array.isArray(value)) return value.length ? value.map((field) => lookup(FIELD_LABELS, String(field))).join(", ") : "없음";
  if (typeof value === "object") return "표시할 수 없는 값";
  const text = String(value);
  switch (key) {
    case "matched_product_id":
      return (Object.hasOwn(log.product_names, text) && log.product_names[text]) || "이름을 확인할 수 없는 상품";
    case "status":
      return lookup(log.item_id === null ? COLLECTION_STATUS_LABELS : ITEM_STATUS_LABELS, text);
    case "price_type":
      return lookup(PRICE_TYPE_LABELS, text);
    case "quantity_unit":
      return lookup(QUANTITY_UNIT_LABELS, text);
    case "sale_price":
    case "regular_price":
      return formatWon(text) ?? text;
    default:
      return text;
  }
}

export type LogChange = { key: string; label: string; before: string; after: string };

export function changesOf(log: Pick<ReviewLog, "item_id" | "before_values" | "after_values" | "product_names">): LogChange[] {
  const rank = (key: string) => (ORDER.includes(key) ? ORDER.indexOf(key) : ORDER.length);
  return [...new Set([...Object.keys(log.before_values), ...Object.keys(log.after_values)])]
    .sort((a, b) => rank(a) - rank(b))
    .map((key) => ({
      key,
      label: FIELD_LABELS[key as ItemField] ?? EXTRA_LABELS[key] ?? "그 밖의 값",
      before: valueText(key, log.before_values[key], log),
      after: valueText(key, log.after_values[key], log),
    }));
}
