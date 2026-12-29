import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createPriceFeed, type FeedResult, type FeedState } from "./price-feed";

/** 이어 읽기·자리 유지·조건 거부. 숨김·경합의 기본 규칙은 deals.test.ts가 같은 모듈로 확인한다. */
type Page = string[];
const T0 = Date.parse("2026-12-23T03:00:00Z");

beforeEach(() => vi.useFakeTimers({ now: T0 }));
afterEach(() => vi.useRealTimers());
const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);

function setup() {
  const states: FeedState<Page, number>[] = [];
  const gone = vi.fn();
  type Call = { signal: AbortSignal; arg: unknown; reply: (r: FeedResult<Page>) => Promise<void> };
  const loads: Call[] = [];
  const mores: Call[] = [];
  const record = (calls: Call[]) => (signal: AbortSignal, arg: unknown) =>
    new Promise<FeedResult<Page>>((resolve) => {
      calls.push({ signal, arg, reply: async (r) => { resolve(r); await pass(0); } });
    });
  const feed = createPriceFeed<Page, number>({
    load: record(loads), loadMore: record(mores), outlineOf: (p) => p.length, onState: (s) => states.push(s), onRegionGone: gone,
  });
  return { feed, loads, mores, gone, last: () => states.at(-1)! };
}
const ok = (page: Page, ttl: number): FeedResult<Page> => ({ kind: "ok", page, ttl });

describe("더 보기", () => {
  it("읽는 동안 앞 목록을 두고, 두 번 눌러도 한 번만 읽는다", async () => {
    const { feed, loads, mores, last } = setup();
    feed.start();
    await loads[0]!.reply(ok(["a"], 90_000));
    feed.more();
    feed.more();
    expect(mores).toHaveLength(1);
    expect(mores[0]!.arg).toEqual(["a"]);
    expect(last()).toEqual({ kind: "ok", page: ["a"], more: "loading" });
    await mores[0]!.reply(ok(["a", "b"], 90_000));
    expect(last()).toEqual({ kind: "ok", page: ["a", "b"], more: "idle" });
  });

  it("새 쪽이 먼저 만료되면 그 시각에 모두 숨기고, 보던 개수를 넘겨 다시 읽는다", async () => {
    const { feed, loads, mores, last } = setup();
    feed.start();
    await loads[0]!.reply(ok(["a"], 50_000));
    await pass(10_000);
    feed.more();
    await pass(2_000); // 2초 늦게 온 응답: 남은 시간은 요청을 시작한 때부터
    await mores[0]!.reply(ok(["a", "b"], 5_000));
    await pass(2_999);
    expect(last().kind).toBe("ok");
    await pass(1);
    expect(last()).toEqual({ kind: "loading", outline: 2 });
    expect(loads[1]!.arg).toBe(2);
  });

  it("새 쪽의 기한이 길어도 앞 쪽의 기한을 늘리지 않는다", async () => {
    const { feed, loads, mores, last } = setup();
    feed.start();
    await loads[0]!.reply(ok(["a"], 5_000));
    feed.more();
    await mores[0]!.reply(ok(["a", "b"], 90_000));
    await pass(5_000);
    expect(last().kind).toBe("loading");
  });

  it("읽는 중에 앞 가격이 만료되면 늦은 응답을 버린다", async () => {
    const { feed, loads, mores, last } = setup();
    feed.start();
    await loads[0]!.reply(ok(["a"], 1_000));
    feed.more();
    await pass(1_000);
    expect(mores[0]!.signal.aborted).toBe(true);
    await mores[0]!.reply(ok(["a", "late"], 90_000));
    expect(last()).toEqual({ kind: "loading", outline: 1 });
  });

  it("오는 동안 기한이 지난 쪽은 보여 주지 않는다", async () => {
    const { feed, loads, mores, last } = setup();
    feed.start();
    await loads[0]!.reply(ok(["a"], 90_000));
    feed.more();
    await pass(2_000);
    await mores[0]!.reply(ok(["a", "b"], 1_000));
    expect(last().kind).toBe("loading");
    await pass(1_000);
    expect(loads).toHaveLength(2);
  });

  it("실패·시간 초과는 앞 목록을 두고 알리며 다시 누를 수 있다", async () => {
    const { feed, loads, mores, last } = setup();
    feed.start();
    await loads[0]!.reply(ok(["a"], 90_000));
    feed.more();
    await pass(8_000);
    expect(last()).toEqual({ kind: "ok", page: ["a"], more: "error" });
    feed.more();
    await mores[1]!.reply(ok(["a", "b"], 90_000));
    expect(last()).toMatchObject({ page: ["a", "b"], more: "idle" });
  });

  it("이어 읽을 수 없으면 처음부터, 지역이 없어지면 가격을 지운다", async () => {
    const { feed, loads, mores, gone, last } = setup();
    feed.start();
    await loads[0]!.reply(ok(["a"], 90_000));
    feed.more();
    await mores[0]!.reply({ kind: "restart" });
    expect(loads).toHaveLength(2);
    await loads[1]!.reply(ok(["a"], 90_000));
    feed.more();
    await mores[1]!.reply({ kind: "region-gone" });
    expect(last()).toEqual({ kind: "error", rejected: false });
    expect(gone).toHaveBeenCalledTimes(1);
    await pass(200_000);
    expect(loads).toHaveLength(2); // 지운 목록의 예약이 남아 다시 읽지 않는다
  });

  it("화면을 떠나면 이어 읽기도 끊는다", async () => {
    const { feed, loads, mores, last } = setup();
    feed.start();
    await loads[0]!.reply(ok(["a"], 90_000));
    feed.more();
    feed.suspend();
    expect(mores[0]!.signal.aborted).toBe(true);
    await mores[0]!.reply(ok(["a", "b"], 90_000));
    expect(last()).toEqual({ kind: "loading", outline: 1 });
  });
});

it("서버가 거부한 조건은 실패와 구분하고, 실패 뒤에는 보던 자리를 이어 가지 않는다", async () => {
  const { feed, loads, last } = setup();
  feed.start();
  await loads[0]!.reply({ kind: "rejected" });
  expect(last()).toEqual({ kind: "error", rejected: true });
  feed.start();
  await loads[1]!.reply(ok(["a"], 90_000));
  feed.start();
  await loads[2]!.reply({ kind: "error" });
  expect(last()).toEqual({ kind: "error", rejected: false });
  feed.start();
  expect(last()).toEqual({ kind: "loading", outline: null });
});

describe("요청이 많아 막힘(429)", () => {
  const busy = (ms: number): FeedResult<Page> => {
    const until = Date.now() + ms;
    return { kind: "busy", wait: { seconds: ms / 1000, left: () => Math.max(0, until - Date.now()) } };
  };
  it("일반 실패와 구분하고 저절로 다시 부르지 않는다", async () => {
    const { feed, loads, last } = setup();
    feed.start();
    await loads[0]!.reply(busy(12_000));
    expect(last()).toMatchObject({ kind: "error", rejected: false, wait: { seconds: 12 } });
    await pass(200_000);
    expect(loads).toHaveLength(1);
  });
  it("기다릴 시간이 남았으면 화면으로 돌아와도 부르지 않고, 지났으면 부른다", async () => {
    const { feed, loads, last } = setup();
    feed.start();
    await loads[0]!.reply(busy(12_000));
    await pass(11_999);
    feed.resume();
    expect(loads).toHaveLength(1);
    expect(last().kind).toBe("error"); // 안내를 지우지 않는다
    await pass(1);
    feed.resume();
    expect(loads).toHaveLength(2);
  });
  it("보이던 가격을 갱신하다 막히면 앞 가격을 남기지 않는다", async () => {
    const { feed, loads, last } = setup();
    feed.start();
    await loads[0]!.reply(ok(["a"], 1_000));
    await pass(1_000);
    await loads[1]!.reply(busy(12_000));
    expect(last()).toMatchObject({ kind: "error" });
  });
});
