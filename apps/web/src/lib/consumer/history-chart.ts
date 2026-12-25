/** 가격 이력 그래프의 자리 계산. 여기의 숫자는 점을 놓을 자리에만 쓰고 화면의 금액은 서버 문자열을 그대로 쓴다. */
import { formatDecimal } from "@/lib/money";

export type Scale = { lo: number; hi: number; ticks: { value: number; label: string }[] };

/** 1·2·5 × 10ⁿ 가운데 raw보다 작지 않은 첫 값 */
function niceStep(raw: number): number {
  const power = 10 ** Math.floor(Math.log10(raw));
  return (([1, 2, 5].find((m) => m * power >= raw * (1 - 1e-9)) ?? 10) * power);
}

/**
 * 세로축. 0에서 시작하지 않는 대신 범위를 가장 큰 값의 10%보다 좁히지 않는다.
 * 그러지 않으면 10원 차이가 그래프 끝에서 끝까지 벌어져 크게 달라 보인다.
 * minStep은 금액의 가장 작은 단위(원 1, 단위가격 0.01)
 */
export function priceScale(values: readonly number[], minStep: number): Scale {
  const [min, max] = values.reduce(([a, b], v) => [Math.min(a, v), Math.max(b, v)], [Infinity, -Infinity]);
  const spare = Math.max(0, max * 0.1 - (max - min)) / 2;
  const [low, high] = [Math.max(0, min - spare), max + spare];
  const step = high > low ? Math.max(niceStep((high - low) / 4), minStep) : minStep;
  const first = Math.floor(low / step + 1e-9);
  const last = Math.max(Math.ceil(high / step - 1e-9), first + 1);
  const digits = Math.max(0, -Math.floor(Math.log10(step) + 1e-9));
  const ticks = Array.from({ length: last - first + 1 }, (_, i) => {
    const value = (first + i) * step;
    return { value, label: formatDecimal(value.toFixed(digits)) ?? "" };
  });
  return { lo: first * step, hi: last * step, ticks };
}

const DAY_MS = 86_400_000;
const dayNumber = (day: string) => Date.parse(`${day}T00:00:00Z`) / DAY_MS;

/** 기간 안의 자리(0~1). 실제 날짜 수에 비례한다 */
export const dayRatio = (day: string, from: string, to: string) => (dayNumber(day) - dayNumber(from)) / (dayNumber(to) - dayNumber(from));

/** 가로축 날짜 4개. 양끝은 조회 기간의 첫날과 마지막 날 */
export function dayTicks(from: string, to: string): string[] {
  const [a, b] = [dayNumber(from), dayNumber(to)];
  return [0, 1, 2, 3].map((i) => new Date(Math.round(a + ((b - a) * i) / 3) * DAY_MS).toISOString().slice(0, 10));
}

// 색만으로는 6곳을 구분할 수 없어(색각 이상) 모양을 함께 쓴다. 모양은 8가지, 9번째부터는 속을 비운다
const COLORS = ["#008059", "#2f56b8", "#c2560c", "#9a4fc0", "#c2255c", "#0b8aa6"] as const;
/** 가운데가 (0, 0)이고 지름이 약 14인 도형 */
const SHAPES = [
  "M-6.5 0a6.5 6.5 0 1 0 13 0a6.5 6.5 0 1 0-13 0Z",
  "M-6-6H6V6H-6Z",
  "M0-7.5L7.5 6H-7.5Z",
  "M0-8L8 0L0 8L-8 0Z",
  "M-3-7H3V-3H7V3H3V7H-3V3H-7V-3H-3Z",
  "M0 7.5L-7.5-6H7.5Z",
  "M-3.8-6.5H3.8L7.5 0L3.8 6.5H-3.8L-7.5 0Z",
  "M0-8.5L2.4-3L8.2-2.6L3.8 1.3L5.2 7L0 3.9L-5.2 7L-3.8 1.3L-8.2-2.6L-2.4-3Z",
] as const;
export type Mark = { color: string; path: string; hollow: boolean };

/** 마트의 순서로 정한다. 마트 16곳까지 모양이 모두 다르고 48곳까지 색과 모양의 짝이 다르다. */
export const markOf = (index: number): Mark => ({
  color: COLORS[index % COLORS.length]!,
  path: SHAPES[index % SHAPES.length]!,
  hollow: Math.floor(index / SHAPES.length) % 2 === 1,
});

export type Dot = { id: string; x: number; y: number };
const REACH = 22; // 44px 단추만큼
const CLEAR = 10; // 손가락으로 이만큼은 가려 누르기 어렵다

/** 누른 자리의 점. 하나가 뚜렷이 가까우면 그 점만, 아니면 후보를 가까운 순으로 돌려준다. */
export function dotsAt(dots: readonly Dot[], x: number, y: number): string[] {
  const near = dots
    .map((dot) => ({ id: dot.id, distance: Math.hypot(dot.x - x, dot.y - y) }))
    .filter((d) => d.distance <= REACH)
    .sort((a, b) => a.distance - b.distance);
  return near.filter((d) => d.distance < near[0]!.distance + CLEAR).map((d) => d.id);
}
