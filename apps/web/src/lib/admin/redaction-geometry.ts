/**
 * 영수증 가림 상자 좌표 계산(순수 함수).
 * 좌표는 이미지 표시 크기 기준 0~1 정규화 값이다. 렌더 크기·devicePixelRatio·스크롤과 무관하다.
 */

export const MAX_BOXES = 50;
/** 이보다 작은 드래그는 실수 클릭으로 보고 버린다(정규화 단위). */
export const MIN_SIDE = 0.005;

export type Box = { x: number; y: number; width: number; height: number };
export type Point = { x: number; y: number };
export type ViewRect = { left: number; top: number; width: number; height: number };

const clamp01 = (v: number): number => (Number.isFinite(v) ? Math.min(1, Math.max(0, v)) : 0);

/** 화면 좌표(clientX/Y) → 이미지 표시 영역 기준 0~1. 영역 밖은 경계로 자른다. */
export function toNormalized(clientX: number, clientY: number, rect: ViewRect): Point | null {
  if (!(rect.width > 0) || !(rect.height > 0)) return null;
  return { x: clamp01((clientX - rect.left) / rect.width), y: clamp01((clientY - rect.top) / rect.height) };
}

/** 두 점으로 상자를 만든다. 너무 작으면 null. */
export function boxFromPoints(a: Point, b: Point): Box | null {
  const x1 = clamp01(Math.min(a.x, b.x));
  const y1 = clamp01(Math.min(a.y, b.y));
  const x2 = clamp01(Math.max(a.x, b.x));
  const y2 = clamp01(Math.max(a.y, b.y));
  const width = x2 - x1;
  const height = y2 - y1;
  if (!(width >= MIN_SIDE) || !(height >= MIN_SIDE)) return null;
  return { x: x1, y: y1, width, height };
}

/**
 * 임의 상자를 0~1 안으로 자른다. 크기가 없어지거나 숫자가 아니면 null.
 * 최소 크기(MIN_SIDE)는 새로 끄는 드래그에만 적용한다. 서버가 가진 양수 크기의 상자(계약 5.6.2)는 얇아도 그대로 보존한다.
 */
export function clampBox(box: Box): Box | null {
  if (![box.x, box.y, box.width, box.height].every(Number.isFinite) || !(box.width > 0) || !(box.height > 0)) return null;
  // 이미 경계 안이면 값을 그대로 둔다(뺄셈으로 다시 계산하면 0.1+0.2 같은 부동소수 오차가 생긴다)
  if (box.x >= 0 && box.y >= 0 && box.x + box.width <= 1 && box.y + box.height <= 1) return { ...box };
  const x0 = clamp01(box.x);
  const y0 = clamp01(box.y);
  const x1 = clamp01(box.x + box.width);
  const y1 = clamp01(box.y + box.height);
  return x1 > x0 && y1 > y0 ? { x: x0, y: y0, width: x1 - x0, height: y1 - y0 } : null;
}

/** 상자를 더한다. 상한(50개)을 넘으면 그대로 돌려준다. */
export function addBox(boxes: readonly Box[], box: Box | null): Box[] {
  if (!box || boxes.length >= MAX_BOXES) return [...boxes];
  return [...boxes, box];
}

export function removeBox(boxes: readonly Box[], index: number): Box[] {
  return boxes.filter((_, i) => i !== index);
}

/** 화면에 표시할 CSS 퍼센트 값. */
export function boxStyle(box: Box): { left: string; top: string; width: string; height: string } {
  const pct = (v: number) => `${(v * 100).toFixed(3)}%`;
  return { left: pct(box.x), top: pct(box.y), width: pct(box.width), height: pct(box.height) };
}

export function sameBoxes(a: readonly Box[], b: readonly Box[]): boolean {
  return a.length === b.length && a.every((v, i) => {
      const w = b[i];
      return w !== undefined && v.x === w.x && v.y === w.y && v.width === w.width && v.height === w.height;
    });
}

/** 키보드로 상자를 옮기거나 키운다(정규화 단위 step). 경계 안으로 유지한다. */
export function nudgeBox(box: Box, dx: number, dy: number): Box {
  const x = Math.min(1 - box.width, Math.max(0, box.x + dx));
  const y = Math.min(1 - box.height, Math.max(0, box.y + dy));
  return { ...box, x, y };
}

/** 키보드로 크기를 바꾼다(오른쪽·아래 모서리 기준). 최소 크기 미만·경계 밖으로는 가지 않는다. */
export function resizeBox(box: Box, dw: number, dh: number): Box {
  const width = Math.min(1 - box.x, Math.max(MIN_SIDE, box.width + dw));
  const height = Math.min(1 - box.y, Math.max(MIN_SIDE, box.height + dh));
  return { ...box, width, height };
}

/** 키보드로 처음 만드는 상자(가운데, 폭 40%·높이 8%). */
export const DEFAULT_BOX: Box = { x: 0.3, y: 0.46, width: 0.4, height: 0.08 };

const pct = (v: number) => `${Math.round(v * 100)}%`;

/** 화면 낭독용 설명: 위치·크기 네 값 모두(가로 위치, 세로 위치, 폭, 높이). */
export function describeBox(box: Box): string {
  return `가로 위치 ${pct(box.x)}, 세로 위치 ${pct(box.y)}, 폭 ${pct(box.width)}, 높이 ${pct(box.height)}`;
}

/** 삭제 뒤 초점을 둘 줄 번호(같은 자리의 다음 줄, 마지막이었으면 앞줄). 남은 상자가 없으면 null. */
export function focusAfterRemove(removedIndex: number, remaining: number): number | null {
  if (remaining <= 0) return null;
  return Math.min(removedIndex, remaining - 1);
}
