/** 행사 가격의 표시 문구. 금액·단가는 서버 값을 그대로 쓰고 여기서 계산하지 않는다(PLAN 2절). */
import { kstDateOf, kstLocalOf, lastDayOf } from "@/lib/admin/kst";
import type { Offer } from "@/lib/consumer/public-api";
import { formatDecimal } from "@/lib/money";

const UNIT_LABELS: Record<Offer["product"]["quantity_unit"], string> = {
  g: "g", kg: "kg", mL: "mL", L: "L", ea: "개", bunch: "단", net: "망", pack: "팩",
};

const SOURCE_LABELS: Record<Offer["source_type"], string> = {
  FLYER: "전단지",
  RECEIPT: "영수증",
  PRICE_TAG: "가격표",
  MANUAL: "직접 확인",
  BULK_IMPORT: "일괄 등록",
};

const amount = (quantity: string, unit: Offer["product"]["quantity_unit"]) =>
  `${formatDecimal(quantity) ?? quantity}${UNIT_LABELS[unit] ?? unit}`;

/** 가격 기록의 규격. 예: "900mL × 2", "10개입", "1망" */
export function specText({ quantity, quantity_unit, pack_count }: Offer["product"]): string {
  const base = amount(quantity, quantity_unit) + (quantity_unit === "ea" && quantity !== "1" ? "입" : "");
  return pack_count > 1 ? `${base} × ${pack_count}` : base;
}

/** 이름 아래 줄. 예: "국산 · 10개입" */
export function productText(product: Offer["product"]): string {
  return [product.brand, product.origin, specText(product)].filter(Boolean).join(" · ");
}

/** "100g당 249원". 소수부가 0뿐이면 뗀다. 단위가격이 없으면 null */
export function unitPriceText(unit: Offer["unit_price"]): string | null {
  const value = unit && formatDecimal(unit.value.replace(/\.0+$/, ""));
  return unit && value ? `${amount(unit.base_quantity, unit.base_unit)}당 ${value}원` : null;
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

/**
 * 행사 기간(KST). 종료는 제외 경계라 "마지막 날"로 바꿔 보여 준다. 자정에 끝나지 않으면 시각까지 적는다.
 * 해가 바뀌면 연도를 붙인다. 읽을 수 없으면 null
 */
export function periodText(from: string, until: string): string | null {
  const start = kstDateOf(from);
  const last = lastDayOf(until);
  const end = last ?? kstDateOf(until);
  if (!start || !end) return null;
  const years = start.slice(0, 4) !== end.slice(0, 4);
  const time = last ? "" : ` ${kstLocalOf(until)?.slice(11)} 전`;
  if (start === end) return `${dotted(start, false)}${time || " 하루"}`;
  return `${dotted(start, years)}–${dotted(end, years)}${time}`;
}

export function sourceText(offer: Pick<Offer, "store" | "source_type">): string {
  return `${offer.store.name} ${SOURCE_LABELS[offer.source_type] ?? "출처 확인 중"}`;
}
