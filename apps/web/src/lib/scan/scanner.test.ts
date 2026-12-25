import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Decoded } from "./decoder";
import type { LookupResult } from "./lookup";
import { createScanner, keepsFrame, type ScanState } from "./scanner";

const RAMEN: Decoded = { format: "EAN13", text: "8801043014809" };
const EGGS: Decoded = { format: "EAN8", text: "96385074" };
/** 가짜 시간으로 프레임 10개 넘게 돌린다. 실제 시간에 기대지 않아 부하가 걸려도 도는 양이 같다(T25 리뷰 S3-1) */
const settle = () => vi.advanceTimersByTimeAsync(15);

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

function setup({ frames = [] as (Decoded | null)[], ...over }: { frames?: (Decoded | null)[] } & Partial<Parameters<typeof createScanner>[0]> = {}) {
  const cameras: { on: boolean; lost: () => void }[] = [];
  const states: ScanState[] = [];
  const queue = [...frames];
  const decode = vi.fn(async () => queue.shift() ?? null);
  const lookup = vi.fn(async (): Promise<LookupResult> => ({ kind: "found", productId: "p1" }));
  const onFound = vi.fn();
  const scanner = createScanner({
    openCamera: async (signal, onLost) => {
      const camera = { on: !signal.aborted, lost: onLost };
      cameras.push(camera);
      signal.addEventListener("abort", () => (camera.on = false));
    },
    grab: () => ({}) as ImageData,
    loadDecoder: async () => decode,
    lookup,
    onState: (state) => states.push(state),
    onFound,
    intervalMs: 1,
    readMs: 3,
    ...over,
  });
  return { scanner, cameras, states, decode, lookup, onFound, queue, last: () => states.at(-1), on: () => cameras.filter((c) => c.on).length };
}

describe("인식과 조회", () => {
  it("같은 값 2번이면 카메라를 끄고 한 번만 조회해 상품을 연다", async () => {
    const t = setup({ frames: [RAMEN, EGGS, RAMEN, RAMEN, RAMEN] });
    t.scanner.start();
    await settle();
    expect(t.lookup.mock.calls).toEqual([["8801043014809", expect.any(AbortSignal)]]);
    expect(t.onFound.mock.calls).toEqual([["p1"]]);
    expect(t.on()).toBe(0);
    expect(t.states.map((s) => s.kind)).toEqual(["starting", "scanning", "read", "found"]);
    expect(t.decode).toHaveBeenCalledTimes(4);
  });

  it("체크 숫자가 틀린 값은 조회하지 않는다", async () => {
    const wrong = { format: "EAN13", text: "8801043014808" };
    const t = setup({ frames: [wrong, wrong, wrong] });
    t.scanner.start();
    await settle();
    expect(t.lookup).not.toHaveBeenCalled();
    // 틀린 값을 모두 읽고도 계속 찾고 있다
    expect(t.decode.mock.calls.length).toBeGreaterThan(10);
    t.scanner.dispose();
  });

  it("미등록이면 카메라를 끈 채 안내하고, 다시 스캔하면 새로 켠다", async () => {
    const t = setup({ frames: [RAMEN, RAMEN], lookup: async () => ({ kind: "missing" }) });
    t.scanner.start();
    await settle();
    expect(t.last()).toEqual({ kind: "result", code: "8801043014809", problem: "missing" });
    expect(t.on()).toBe(0);
    t.scanner.start();
    await settle();
    expect(t.last()).toEqual({ kind: "scanning" });
    expect(t.on()).toBe(1);
    t.scanner.dispose();
  });

  it("다시 스캔·새 조회·떠난 뒤 늦게 온 응답은 무시한다", async () => {
    const answers: ((result: LookupResult) => void)[] = [];
    const t = setup({ lookup: () => new Promise((resolve) => answers.push(resolve)) });
    t.scanner.look("1");
    t.scanner.start();
    t.scanner.look("2");
    t.scanner.look("3");
    answers[0]!({ kind: "found", productId: "old" });
    answers[1]!({ kind: "missing" });
    await settle();
    expect(t.last()).toEqual({ kind: "looking", code: "3" });
    t.scanner.dispose();
    answers[2]!({ kind: "found", productId: "late" });
    await settle();
    expect(t.onFound).not.toHaveBeenCalled();
    expect(t.last()).toEqual({ kind: "looking", code: "3" });
  });

  it("앞 프레임이 끝나기 전에는 다음을 해독하지 않는다", async () => {
    const slow = vi.fn(() => new Promise<null>(() => {}));
    const t = setup({ loadDecoder: async () => slow });
    t.scanner.start();
    await settle();
    expect(slow).toHaveBeenCalledTimes(1);
    t.scanner.dispose();
  });
});

describe("읽은 번호 보여 주기", () => {
  const CODE = "8801043014809";
  const scan = async (over: Parameters<typeof setup>[0] = {}) => {
    const t = setup({ frames: [RAMEN, RAMEN], readMs: 800, ...over });
    t.scanner.start();
    await settle();
    return t;
  };

  it("카메라를 끄고 0.8초 보여 준 뒤 넘어간다. 조회는 그동안 끝나 더 기다리지 않는다", async () => {
    const t = await scan();
    expect([t.on(), t.last()]).toEqual([0, { kind: "read", code: CODE }]);
    expect(t.lookup).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(780);
    expect(t.onFound).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(20);
    expect(t.onFound.mock.calls).toEqual([["p1"]]);
    expect(t.last()).toEqual({ kind: "found", code: CODE, scanned: true });
  });

  it("조회가 더 걸리면 찾는 중으로 이어지고, 오면 바로 넘어간다", async () => {
    let answer!: (result: LookupResult) => void;
    const t = await scan({ lookup: () => new Promise((resolve) => (answer = resolve)) });
    await vi.advanceTimersByTimeAsync(800);
    expect(t.last()).toEqual({ kind: "looking", code: CODE, scanned: true });
    answer({ kind: "found", productId: "p2" });
    await vi.advanceTimersByTimeAsync(0);
    expect(t.onFound.mock.calls).toEqual([["p2"]]);
    expect(t.last()).toEqual({ kind: "found", code: CODE, scanned: true, waited: true });
  });

  it("찾지 못해도 읽은 번호를 다 보여 준 뒤에 안내한다", async () => {
    const t = await scan({ lookup: async () => ({ kind: "missing" }) });
    expect(t.last()?.kind).toBe("read");
    await vi.advanceTimersByTimeAsync(800);
    expect(t.last()).toEqual({ kind: "result", code: CODE, problem: "missing" });
  });

  it("보여 주는 동안 떠나면 이동하지 않고 타이머를 치운다", async () => {
    const t = await scan();
    t.scanner.dispose();
    await vi.advanceTimersByTimeAsync(0);
    expect(vi.getTimerCount()).toBe(0);
    await vi.advanceTimersByTimeAsync(2_000);
    expect(t.onFound).not.toHaveBeenCalled();
    expect(t.last()?.kind).toBe("read");
  });

  it("보여 주는 동안 숨으면 이동하지 않고, 돌아오면 다시 스캔한다", async () => {
    const t = await scan();
    t.scanner.hide();
    await vi.advanceTimersByTimeAsync(2_000);
    expect([t.last(), t.onFound.mock.calls.length, vi.getTimerCount()]).toEqual([{ kind: "paused" }, 0, 0]);
    t.scanner.show();
    await settle();
    expect(t.last()).toEqual({ kind: "scanning" });
    t.scanner.dispose();
  });

  it("조회가 끝나기 전에 숨어도 찾는 중으로 바뀌지 않는다(T26 재리뷰 M17)", async () => {
    const t = await scan({ lookup: () => new Promise(() => {}) });
    t.scanner.hide();
    await settle();
    expect(t.last()).toEqual({ kind: "paused" });
  });

  it("카메라를 끄기 전에 알려 읽은 프레임을 먼저 멈춰 보일 수 있다", async () => {
    let onWhenRead: number | null = null;
    const t = setup({ frames: [RAMEN, RAMEN], onState: (state) => void (state.kind === "read" && (onWhenRead = t.on())) });
    t.scanner.start();
    await settle();
    expect([onWhenRead, t.on()]).toEqual([1, 0]);
  });

  it("직접 입력한 번호는 보여 주지 않고 바로 넘어간다", async () => {
    const t = setup({ readMs: 800 });
    t.scanner.look(CODE);
    await vi.advanceTimersByTimeAsync(0);
    expect(t.states.map((s) => s.kind)).toEqual(["looking", "found"]);
    expect(t.onFound).toHaveBeenCalledTimes(1);
  });
});

describe("카메라 종료", () => {
  it("화면을 떠나면 끄고 더 알리지 않는다", async () => {
    const t = setup();
    t.scanner.start();
    await settle();
    expect(t.on()).toBe(1);
    const count = t.states.length;
    t.scanner.dispose();
    await settle();
    expect(t.on()).toBe(0);
    expect(t.states).toHaveLength(count);
  });

  it("숨기면 끄고 돌아오면 다시 켠다", async () => {
    const t = setup();
    t.scanner.start();
    await settle();
    t.scanner.hide();
    expect([t.on(), t.last()]).toEqual([0, { kind: "paused" }]);
    t.scanner.show();
    await settle();
    expect([t.on(), t.last()]).toEqual([1, { kind: "scanning" }]);
    t.scanner.dispose();
  });

  it("권한을 묻는 동안 숨기면 그 실행은 버린다", async () => {
    const signals: AbortSignal[] = [];
    const allow: (() => void)[] = [];
    const t = setup({ openCamera: (signal) => (signals.push(signal), new Promise((resolve) => allow.push(resolve))) });
    t.scanner.start();
    t.scanner.hide();
    allow[0]!();
    await settle();
    expect(signals[0]!.aborted).toBe(true);
    expect(t.last()).toEqual({ kind: "paused" });
  });

  it("마지막 프레임을 해독하는 동안 숨기면 그 값으로 조회하지 않는다(T25 재리뷰 S01)", async () => {
    const reads: ((decoded: Decoded) => void)[] = [];
    const t = setup({ loadDecoder: async () => () => new Promise((resolve) => reads.push(resolve)) });
    t.scanner.start();
    await settle();
    reads[0]!(RAMEN);
    await settle();
    t.scanner.hide();
    reads[1]!(RAMEN);
    await settle();
    expect(t.lookup).not.toHaveBeenCalled();
    expect(t.last()).toEqual({ kind: "paused" });
  });

  it("숨기거나 떠난 뒤에는 해독을 되풀이하지 않는다(T25 재리뷰 S06)", async () => {
    for (const leave of ["hide", "dispose"] as const) {
      const t = setup();
      t.scanner.start();
      await settle();
      t.scanner[leave]();
      const count = t.decode.mock.calls.length;
      expect(count).toBeGreaterThan(1);
      await settle();
      expect(t.decode).toHaveBeenCalledTimes(count);
    }
  });

  it("결과 안내 중에는 숨겼다 돌아와도 카메라를 켜지 않는다", async () => {
    const t = setup({ lookup: async () => ({ kind: "missing" }) });
    t.scanner.look("1");
    await settle();
    t.scanner.hide();
    t.scanner.show();
    await settle();
    expect(t.last()?.kind).toBe("result");
    expect(t.cameras).toHaveLength(0);
  });

  it("해독기를 못 불러오거나 해독 중 오류가 나면 끄고 알린다", async () => {
    const broken = [{ loadDecoder: () => Promise.reject(new Error("404")) }, { loadDecoder: async () => () => Promise.reject(new Error("wasm")) }];
    for (const over of broken) {
      const t = setup(over);
      t.scanner.start();
      await settle();
      expect([t.on(), t.last()]).toEqual([0, { kind: "camera-off", problem: "decoder" }]);
    }
  });

  it("권한 거부를 알리고, 직접 입력 조회는 그대로 된다", async () => {
    const t = setup({ openCamera: () => Promise.reject(new DOMException("", "NotAllowedError")) });
    t.scanner.start();
    await settle();
    expect(t.last()).toEqual({ kind: "camera-off", problem: "denied" });
    t.scanner.look("96385074");
    await settle();
    expect(t.onFound).toHaveBeenCalledWith("p1");
  });

  it("취소된 실행에서 늦게 온 카메라 오류는 조회 중·결과 안내를 덮지 않는다", async () => {
    const deny: ((error: unknown) => void)[] = [];
    let answer!: (result: LookupResult) => void;
    const t = setup({
      openCamera: () => new Promise((_resolve, reject) => deny.push(reject)),
      lookup: () => new Promise((resolve) => (answer = resolve)),
    });
    const denied = new DOMException("", "NotAllowedError");

    // 권한 창이 떠 있는 동안 번호를 직접 넣었고, 조회 중에 거부가 온다
    t.scanner.start();
    t.scanner.look("96385074");
    deny[0]!(denied);
    await settle();
    expect(t.last()).toEqual({ kind: "looking", code: "96385074" });

    // 이번에는 결과 안내가 나온 뒤에 거부가 온다
    t.scanner.start();
    t.scanner.look("96385074");
    answer({ kind: "missing" });
    await settle();
    deny[1]!(denied);
    await settle();
    expect(t.last()).toEqual({ kind: "result", code: "96385074", problem: "missing" });
  });

  it("쓰는 중에 카메라를 빼앗기면 남은 track도 끈다", async () => {
    const t = setup();
    t.scanner.start();
    await settle();
    t.cameras[0]!.lost();
    expect([t.on(), t.last()]).toEqual([0, { kind: "camera-off", problem: "busy" }]);
  });
});

describe("멈춘 카메라 화면", () => {
  const code = "8801043014809";
  it.each<[boolean, ScanState]>([
    [true, { kind: "read", code }],
    [true, { kind: "looking", code, scanned: true }],
    [true, { kind: "found", code, scanned: true, waited: true }],
    [false, { kind: "looking", code }],
    [false, { kind: "found", code }],
    [false, { kind: "found", code, scanned: undefined, waited: undefined }], // 직접 입력한 번호를 찾았을 때의 실제 모양
    [false, { kind: "starting" }],
    [false, { kind: "scanning" }],
    [false, { kind: "paused" }],
    [false, { kind: "camera-off", problem: "busy" }],
    [false, { kind: "result", code, problem: "error" }],
  ])("둔다: %s, %j", (kept, state) => {
    expect(keepsFrame(state)).toBe(kept);
  });
});
