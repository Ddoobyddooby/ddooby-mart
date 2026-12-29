/**
 * 공개 계산 경로의 429(contract 5.23). 가격 체크와 장바구니가 한도를 나눠 쓰므로 기다릴 시간도 함께 기억한다.
 * 기다리는 동안에는 화면을 옮기거나 값을 바꿔도 요청을 보내지 않는다. 이 탭의 메모리에만 둔다.
 */
import { stopwatch } from "@/lib/consumer/price-feed";

export type Wait = {
  /** 서버가 알려 준 기다릴 시간(초). 없거나 이상하면 null */
  seconds: number | null;
  /** 저절로 다시 부르면 안 되는 남은 시간(ms) */
  left: () => number;
};

/** 이보다 길면 이상한 값으로 본다. 한도는 60초마다 풀린다 */
const MAX_SECONDS = 600;
const UNKNOWN_MS = 60_000;

export function retrySeconds(header: string | null): number | null {
  const text = header?.trim() ?? "";
  const seconds = /^\d{1,10}$/.test(text) ? Number(text) : 0;
  return seconds >= 1 && seconds <= MAX_SECONDS ? seconds : null;
}

export function createRateLimit() {
  let wait: Wait | null = null;
  return {
    /** 아직 기다려야 하면 그 정보, 아니면 null */
    current: () => (wait && wait.left() > 0 ? wait : null),
    block(response: Response): Wait {
      const seconds = retrySeconds(response.headers.get("retry-after"));
      const elapsed = stopwatch();
      const total = seconds === null ? UNKNOWN_MS : seconds * 1000;
      return (wait = { seconds, left: () => Math.max(0, total - elapsed()) });
    },
    /** 사용자가 다시 시도를 눌렀다 */
    clear() {
      wait = null;
    },
  };
}
export type RateLimit = ReturnType<typeof createRateLimit>;

export const calculationLimit = createRateLimit();
