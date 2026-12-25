/**
 * 스캔 화면의 진행. 카메라와 조회는 한 번에 하나이고, 각각 자기 AbortController(run)를 갖는다.
 * run을 취소하면 카메라가 꺼지고 늦게 온 권한·해독·조회 결과는 버려진다.
 */
import { codeFromScan, createConfirm } from "./barcode";
import { cameraProblem, ScanError, type CameraProblem } from "./camera";
import type { Decode } from "./decoder";
import type { LookupProblem, LookupResult } from "./lookup";

export type ScanState =
  | { kind: "starting" }
  | { kind: "scanning" }
  /** 화면이 가려져 카메라를 껐다. 돌아오면 다시 켠다 */
  | { kind: "paused" }
  | { kind: "camera-off"; problem: CameraProblem }
  /** 카메라로 번호를 읽었다. 제대로 찍혔는지 알아보게 잠깐 보여 준다. 조회는 이미 시작했다 */
  | { kind: "read"; code: string }
  /** scanned: 카메라로 읽은 번호. 직접 입력한 번호에는 없다 */
  | { kind: "looking"; code: string; scanned?: true }
  /** waited: 찾는 중이라고 이미 알렸다 */
  | { kind: "found"; code: string; scanned?: true; waited?: true }
  | { kind: "result"; code: string; problem: LookupProblem };

/** 읽은 순간에 멈춘 카메라 화면을 이 상태에서도 두는가. 직접 입력한 번호의 조회와 그 밖의 상태에서는 지운다. */
export const keepsFrame = (state: ScanState): boolean => state.kind === "read" || ("scanned" in state && state.scanned === true);

export type ScannerDeps = {
  /** signal이 취소되면 카메라를 꺼야 한다 */
  openCamera: (signal: AbortSignal, onLost: () => void) => Promise<void>;
  grab: () => ImageData | null;
  loadDecoder: () => Promise<Decode>;
  lookup: (code: string, signal: AbortSignal) => Promise<LookupResult>;
  onState: (state: ScanState) => void;
  onFound: (productId: string) => void;
  /** 한 프레임을 끝내고 다음 프레임까지 쉬는 시간 */
  intervalMs?: number;
  /** 읽은 번호를 보여 주는 시간 */
  readMs?: number;
};

export type Scanner = ReturnType<typeof createScanner>;

export function createScanner({ openCamera, grab, loadDecoder, lookup, onState, onFound, intervalMs = 120, readMs = 800 }: ScannerDeps) {
  let run = new AbortController();
  let state: ScanState = { kind: "paused" };

  const set = (next: ScanState) => {
    state = next;
    onState(next);
  };
  const next = () => {
    run.abort();
    run = new AbortController();
    return run;
  };

  async function start() {
    const mine = next();
    const { signal } = mine;
    const fail = (problem: CameraProblem) => {
      if (signal.aborted) return;
      mine.abort();
      set({ kind: "camera-off", problem });
    };
    set({ kind: "starting" });
    try {
      const [decode] = await Promise.all([
        loadDecoder().catch(() => Promise.reject(new ScanError("decoder"))),
        openCamera(signal, () => fail("busy")),
      ]);
      if (signal.aborted) return;
      set({ kind: "scanning" });
      const code = await read(decode, signal);
      if (code !== null && !signal.aborted) void look(code, true);
    } catch (error) {
      fail(cameraProblem(error));
    }
  }

  async function read(decode: Decode, signal: AbortSignal): Promise<string | null> {
    const confirm = createConfirm();
    while (!signal.aborted) {
      const image = grab();
      const decoded = image && (await decode(image).catch(() => Promise.reject(new ScanError("decoder"))));
      const code = confirm(decoded && codeFromScan(decoded));
      if (code !== null) return code;
      await new Promise((resolve) => setTimeout(resolve, intervalMs));
    }
    return null;
  }

  /** 카메라를 끄고 조회한다. 앞 조회가 남아 있으면 버린다. 카메라로 읽었으면 조회하는 동안 번호를 보여 준다. */
  async function look(code: string, scanned?: true) {
    // 카메라를 끄면 영상이 사라진다. 화면이 읽은 프레임을 먼저 멈춰 보이게 끄기 전에 알린다
    if (scanned) set({ kind: "read", code });
    const { signal } = next();
    if (!scanned) set({ kind: "looking", code });
    let waited: true | undefined;
    const answer = lookup(code, signal);
    if (scanned) {
      let answered = false;
      void answer.then(() => (answered = true));
      await pause(readMs, signal);
      if (signal.aborted) return;
      if (!answered) {
        waited = true;
        set({ kind: "looking", code, scanned });
      }
    }
    const result = await answer;
    if (signal.aborted) return;
    if (result.kind !== "found") return set({ kind: "result", code, problem: result.kind });
    set({ kind: "found", code, scanned, waited });
    onFound(result.productId);
  }

  return {
    start: () => void start(),
    look: (code: string) => void look(code),
    /** 탭 전환·화면 잠금. 읽은 번호를 보여 주던 중이면 못 본 채 넘어가지 않게 다시 스캔한다. 조회와 결과 안내는 그대로 둔다. */
    hide() {
      if (state.kind !== "starting" && state.kind !== "scanning" && state.kind !== "read") return;
      next();
      set({ kind: "paused" });
    },
    show() {
      if (state.kind === "paused") void start();
    },
    /** 화면을 떠난다. 이후 상태를 알리지 않는다. */
    dispose: () => run.abort(),
  };
}

/** signal이 취소되면 타이머를 치우고 바로 끝난다. */
function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const done = () => {
      clearTimeout(timer);
      signal.removeEventListener("abort", done);
      resolve();
    };
    const timer = setTimeout(done, ms);
    signal.addEventListener("abort", done, { once: true });
  });
}
