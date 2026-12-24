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
  | { kind: "looking"; code: string }
  | { kind: "found" }
  | { kind: "result"; code: string; problem: LookupProblem };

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
};

export type Scanner = ReturnType<typeof createScanner>;

export function createScanner({ openCamera, grab, loadDecoder, lookup, onState, onFound, intervalMs = 120 }: ScannerDeps) {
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
      if (code !== null && !signal.aborted) void look(code);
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

  /** 카메라를 끄고 조회한다. 앞 조회가 남아 있으면 버린다. */
  async function look(code: string) {
    const { signal } = next();
    set({ kind: "looking", code });
    const result = await lookup(code, signal);
    if (signal.aborted) return;
    if (result.kind !== "found") return set({ kind: "result", code, problem: result.kind });
    set({ kind: "found" });
    onFound(result.productId);
  }

  return {
    start: () => void start(),
    look: (code: string) => void look(code),
    /** 탭 전환·화면 잠금. 조회와 결과 안내는 카메라가 이미 꺼져 있어 그대로 둔다. */
    hide() {
      if (state.kind !== "starting" && state.kind !== "scanning") return;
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
