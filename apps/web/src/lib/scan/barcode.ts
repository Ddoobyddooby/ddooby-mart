/**
 * 스캔·직접 입력 값을 조회할 번호로 바꾼다. 규칙은 서버(apps/api/app/core/barcode.py)와 같다.
 * 매장 내·쿠폰 범위는 여기서 가르지 않는다: 서버가 422 restricted_barcode로 답한다.
 */

/** GTIN-14로 채워 체크 숫자를 본다. */
export function hasValidCheckDigit(code: string): boolean {
  if (!/^(\d{8}|\d{12,14})$/.test(code)) return false;
  const digits = [...code.padStart(14, "0")].map(Number);
  const sum = digits.slice(0, 13).reduce((total, digit, i) => total + digit * (i % 2 === 0 ? 3 : 1), 0);
  return (10 - (sum % 10)) % 10 === digits[13];
}

/** UPC-E 8자리(첫 자리 0·1, 끝은 UPC-A의 체크 숫자) → UPC-A 12자리. UPC-E가 아니면 null. */
export function expandUpcE(code: string): string | null {
  if (!/^[01]\d{7}$/.test(code)) return null;
  const [system, a, b, c, d, e, last, check] = code;
  const middle =
    last! <= "2" ? `${a}${b}${last}0000${c}${d}${e}`
    : last === "3" ? `${a}${b}${c}00000${d}${e}`
    : last === "4" ? `${a}${b}${c}${d}00000${e}`
    : `${a}${b}${c}${d}${e}0000${last}`;
  const upcA = `${system}${middle}${check}`;
  return hasValidCheckDigit(upcA) ? upcA : null;
}

/**
 * 해독 결과 → 조회할 번호. 체크 숫자가 틀리면 null.
 * zxing-wasm 3.1.9는 UPC-A를 EAN13(앞에 0)으로, UPC-E를 이미 펼친 13자리로 준다. 둘 다 UPC-A 12자리로 맞춘다.
 * UPC-E가 8자리로 오더라도 EAN-8로 조회하지 않는다.
 */
export function codeFromScan({ format, text }: { format: string; text: string }): string | null {
  const code = format === "UPCE" && text.length === 8 ? expandUpcE(text) : text;
  if (code === null || !hasValidCheckDigit(code)) return null;
  return code.length === 13 && code.startsWith("0") ? code.slice(1) : code;
}

const compact = (value: string) => value.replace(/[\s-]/g, "");

/**
 * 사람이 넣은 8자리가 UPC-E이면 UPC-A 12자리, 아니면 null. 직접 입력과 검색창이 함께 쓴다.
 * 0으로 시작하는 EAN-8은 모두 매장 내 번호라 상품일 수 없다. UPC-E로 맞으면 UPC-E로 읽는다. 1로 시작하면 EAN-8이다.
 */
export function upcAFromInput(value: string): string | null {
  const code = compact(value);
  return code.startsWith("0") ? expandUpcE(code) : null;
}

/** 직접 입력 → 조회할 번호. 형식·체크 숫자가 틀리면 null. */
export function codeFromInput(value: string): string | null {
  const code = compact(value);
  return upcAFromInput(code) ?? (hasValidCheckDigit(code) ? code : null);
}

/** 같은 값이 연속 2번 나오면 그 값을 돌려준다. 못 읽은 프레임은 세지 않고, 다른 값이 나오면 다시 센다. */
export function createConfirm(): (code: string | null) => string | null {
  let last: string | null = null;
  return (code) => {
    if (code === null) return null;
    if (code === last) return code;
    last = code;
    return null;
  };
}
