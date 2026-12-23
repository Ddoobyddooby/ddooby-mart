/** 가격 응답을 검사하는 작은 함수들. 특가(deals.ts)·검색(search.ts)·상품 상세(product-prices.ts)가 같은 기준을 쓴다. */
import { UNIT_LABELS } from "@/lib/consumer/offer-text";

export type Obj = Record<string, unknown>;
export const isObj = (v: unknown): v is Obj => typeof v === "object" && v !== null && !Array.isArray(v);
export const isText = (v: unknown): v is string => typeof v === "string" && v.trim() !== "";
export const isTextOrNull = (v: unknown) => v === null || isText(v);
export const isCount = (v: unknown, min: number) => Number.isInteger(v) && (v as number) >= min;
export const isPositive = (v: unknown) => typeof v === "string" && v.length <= 40 && /^\d+(\.\d+)?$/.test(v) && /[1-9]/.test(v);
export const isWon = (v: unknown) => isPositive(v) && !(v as string).includes(".");
/** 서버가 소수 두 자리로 반올림한 단가. 양수도 0.00이 될 수 있어 0을 허용한다(contract 1.1, 재리뷰 S2-R1-1). */
export const isUnitValue = (v: unknown) => typeof v === "string" && v.length <= 40 && /^\d+\.\d{2}$/.test(v);
export const isTime = (v: unknown): v is string =>
  typeof v === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)$/.test(v) && !Number.isNaN(Date.parse(v));
export const isKeyOf = (labels: object, v: unknown) => typeof v === "string" && Object.hasOwn(labels, v);
export const isUnitPrice = (v: unknown) =>
  isObj(v) && isUnitValue(v.value) && isPositive(v.base_quantity) && isKeyOf(UNIT_LABELS, v.base_unit);
/** 규격 세 필드가 모두 믿을 수 있는 값인지 */
export const hasSpec = (o: Obj) => isPositive(o.quantity) && isKeyOf(UNIT_LABELS, o.quantity_unit) && isCount(o.pack_count, 1);
