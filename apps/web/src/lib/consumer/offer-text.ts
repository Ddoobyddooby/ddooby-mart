/** 행사 가격의 표시 문구. 금액·단가는 서버 값을 그대로 쓰고 여기서 계산하지 않는다(PLAN 2절). */
import { kstDateOf, lastDayOf, startDayOf } from "@/lib/kst";
import type { Offer } from "@/lib/consumer/deals";
import { formatDateLabel } from "@/lib/date";
import { formatDecimal } from "@/lib/money";

export const UNIT_LABELS: Record<Offer["product"]["quantity_unit"], string> = {
  g: "g", kg: "kg", mL: "mL", L: "L", ea: "개", bunch: "단", net: "망", pack: "팩",
};

export const SOURCE_LABELS: Record<Offer["source_type"], string> = {
  FLYER: "전단지",
  RECEIPT: "영수증",
  PRICE_TAG: "가격표",
  MANUAL: "직접 확인",
  BULK_IMPORT: "일괄 등록",
};

const amount = (quantity: string, unit: Offer["product"]["quantity_unit"]) =>
  `${formatDecimal(quantity) ?? quantity}${UNIT_LABELS[unit] ?? unit}`;

type Spec = { quantity: string | null; quantity_unit: Offer["product"]["quantity_unit"] | null; pack_count: number };

/** 규격. 예: "900mL × 2", "10개입", "1망". 수량을 정하지 않은 상품(신선식품)은 빈 문자열 */
export function specText({ quantity, quantity_unit, pack_count }: Spec): string {
  if (quantity === null || quantity_unit === null) return "";
  const base = amount(quantity, quantity_unit) + (quantity_unit === "ea" && quantity !== "1" ? "입" : "");
  return pack_count > 1 ? `${base} × ${pack_count}` : base;
}

/** 이름 아래 줄. 예: "국산 · 10개입" */
export function productText(product: Spec & Pick<Offer["product"], "brand" | "origin">): string {
  return [product.brand, product.origin, specText(product)].filter(Boolean).join(" · ");
}

/** "100g당 249원". 소수부가 0뿐이면 뗀다. 0.00은 반올림된 양수라 "0.01원 미만"으로 적는다. 단위가격이 없으면 null */
export function unitPriceText(unit: Offer["unit_price"]): string | null {
  const value = unit && formatDecimal(unit.value.replace(/\.0+$/, ""));
  if (!unit || !value) return null;
  return `${amount(unit.base_quantity, unit.base_unit)}당 ${value === "0" ? "0.01원 미만" : `${value}원`}`;
}

export type ConditionText = {
  label: string;
  /** 누구나 살 수 있는 가격이 아니거나 여러 개를 사야 하는 가격 */
  special: boolean;
  /** 라벨에 다 담지 못한 조건. 하나도 빠뜨리지 않는다 */
  details: string[];
};

export function conditionText(offer: Pick<Offer, "price_type" | "buy_count" | "free_count" | "conditions">): ConditionText {
  const { description, card_issuer, bundle_quantity, purchase_limit } = offer.conditions;
  const details: string[] = [];
  let label: string;
  switch (offer.price_type) {
    case "PROMOTION":
      label = description ? "조건 확인" : "누구나";
      break;
    case "MEMBER":
      label = "회원 전용";
      break;
    case "CARD":
      label = card_issuer ? `${card_issuer} 결제` : "카드 결제";
      break;
    case "BULK":
      label = `${bundle_quantity ?? "여러 "}개 묶음`;
      details.push("묶음 전체 가격");
      break;
    case "MULTIBUY":
      label = `${offer.buy_count}+${offer.free_count}`;
      details.push(`${offer.buy_count}개 값`);
      break;
    case "CLEARANCE":
      label = "마감 할인";
      break;
  }
  if (description && description !== label) details.push(description);
  if (purchase_limit) details.push(`1회 최대 ${purchase_limit}개`);
  return { label, special: label !== "누구나", details };
}

const dotted = (date: string, withYear: boolean) => (withYear ? date : date.slice(5)).replaceAll("-", ".");

/** KST 벽시계 시각. 초부터는 버린다(종료는 더 이르게 보이는 쪽이라 안전하다). */
const clockOf = (iso: string) => new Date(Date.parse(iso) + 9 * 60 * 60 * 1000).toISOString().slice(11, 16);

/**
 * 행사 기간(KST). 시작·종료가 모두 자정이면 날짜만("12.21–12.24", 종료는 마지막 날),
 * 하나라도 자정이 아니면 양쪽 시각을 분까지 적는다("12.22 18:00–24:00"). 같은 분 안에서 끝나면
 * "10:00–10:00" 대신 "12.22 10:00 1분 미만"으로 적는다. 해가 바뀌면 연도를 붙인다.
 * 읽을 수 없으면 null
 */
export function periodText(from: string, until: string): string | null {
  const [firstDay, lastDay] = [startDayOf(from), lastDayOf(until)];
  const [start, end] = [kstDateOf(from), lastDay ?? kstDateOf(until)];
  if (!start || !end) return null;
  const withYear = start.slice(0, 4) !== end.slice(0, 4);
  const [a, b] = [dotted(start, withYear), dotted(end, withYear)];
  if (firstDay && lastDay) return start === end ? `${a} 하루` : `${a}–${b}`;
  const [opens, closes] = [clockOf(from), lastDay ? "24:00" : clockOf(until)];
  if (start === end && opens === closes) return `${a} ${opens} 1분 미만`;
  return start === end ? `${a} ${opens}–${closes}` : `${a} ${opens}–${b} ${closes}`;
}

/** 한쪽이 열린 기간까지 읽는다. 예: "2026.12.26까지". 양쪽 다 없으면 null */
export function openPeriodText(from: string | null, until: string | null): string | null {
  if (from && until) return periodText(from, until);
  const edge = (iso: string, day: string | null) => {
    const date = day ?? kstDateOf(iso);
    return date && `${formatDateLabel(date)}${day ? "" : ` ${clockOf(iso)}`}`;
  };
  if (until) return `${edge(until, lastDayOf(until))}까지`;
  return from ? `${edge(from, startDayOf(from))}부터` : null;
}

/** 매장과 출처. 전단지가 아니면 그 가격을 본 날(KST)을 붙인다: 행사 기간만으로는 언제 확인했는지 알 수 없다. */
export function sourceText(offer: Pick<Offer, "store" | "source_type" | "observed_at">): string {
  const source = `${offer.store.name} ${SOURCE_LABELS[offer.source_type]}`;
  if (offer.source_type === "FLYER") return source;
  return `${source} · ${checkedText(offer.observed_at)}`;
}

/** 그 가격을 본 날(KST). 예: "2026.12.20 확인" */
export function checkedText(observedAt: string): string {
  const day = kstDateOf(observedAt);
  return day ? `${formatDateLabel(day)} 확인` : "확인일 알 수 없음";
}

/** 할인·마트 화면의 안내(BR-016) */
export const NO_GUARANTEE = "재고와 현재 판매 여부는 보장하지 않아요.";

/** 목록 아래 안내. 전단지가 아닌 출처가 하나라도 있으면 모든 행에 맞는 문구를 쓴다. */
export function cautionText(offers: readonly Pick<Offer, "source_type">[]): string {
  return offers.every((o) => o.source_type === "FLYER")
    ? "전단지 가격은 매장 판매가와 다를 수 있어요."
    : "표시한 가격은 확인한 때의 가격이라 지금 매장 판매가와 다를 수 있어요.";
}
