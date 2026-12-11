/**
 * 금액·비율 표시 전용 모듈 (SPEC 6절, docs/api/contract.md 1.1절).
 *
 * - API는 금액을 "숫자만 담은 문자열"로 준다. 웹은 이 값을 **표시만** 한다.
 * - 가격 계산(차액·평균·비율·단위가격)은 서버 전용이다(PLAN 2절). 이 모듈에도 산술은 없다.
 *   자릿수 구분은 문자열 조작으로만 하므로 Number 정밀도 손실이 없다.
 * - 형식이 틀린 값은 null을 돌려준다. 호출 쪽은 null을 숫자처럼 꾸미지 말고
 *   "가격 확인 불가" 같은 대체 표시를 한다(`components/money/won.tsx`).
 */

/** 원 단위 금액 문자열. 예: "1290", "-500". 형식: `^-?[0-9]+$`, 40자 이하. */
export type Won = string;

/** 비율·단위가격 문자열. 예: "20", "0.15". 형식: `^-?[0-9]+(\.[0-9]+)?$`, 40자 이하. */
export type DecimalStr = string;

const MAX_LENGTH = 40;
const WON_PATTERN = /^-?[0-9]+$/;
const DECIMAL_PATTERN = /^-?[0-9]+(\.[0-9]+)?$/;

function groupThousands(digits: string): string {
  return digits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

function formatValidated(value: string): string {
  const negative = value.startsWith("-");
  const unsigned = negative ? value.slice(1) : value;
  const [intRaw = "", fraction] = unsigned.split(".");
  const intPart = intRaw.replace(/^0+(?=\d)/, "");
  const isZero = /^0+$/.test(intPart) && (fraction === undefined || /^0+$/.test(fraction));
  const sign = negative && !isZero ? "-" : "";
  const grouped = groupThousands(intPart);
  return fraction === undefined ? `${sign}${grouped}` : `${sign}${grouped}.${fraction}`;
}

/** "1290" → "1,290". 형식이 틀리면 null. 단위("원")는 붙이지 않는다. */
export function formatWon(value: Won): string | null {
  if (typeof value !== "string" || value.length > MAX_LENGTH || !WON_PATTERN.test(value)) {
    return null;
  }
  return formatValidated(value);
}

/** DecimalStr 표시: "1000.5" → "1,000.5". 받은 소수 자릿수를 그대로 둔다(반올림 없음). 형식이 틀리면 null. 수량·기준량에도 쓴다. */
export function formatDecimal(value: DecimalStr): string | null {
  if (typeof value !== "string" || value.length > MAX_LENGTH || !DECIMAL_PATTERN.test(value)) {
    return null;
  }
  return formatValidated(value);
}

/** "20" → "20", "1000.5" → "1,000.5". formatDecimal과 같은 규칙. */
export function formatPercent(value: DecimalStr): string | null {
  return formatDecimal(value);
}
