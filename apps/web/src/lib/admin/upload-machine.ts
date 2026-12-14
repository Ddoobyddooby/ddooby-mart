/**
 * 수집 업로드 상태 머신(T11, contract 5.5.1 흐름). React와 떨어진 순수 로직이라 Vitest로 검증한다.
 *
 * 흐름: 생성(POST /admin/collections) → 슬롯마다 [서명 URL 확인·재발급 → Storage PUT(진행률) → verify] → 모두 VERIFIED면 finalize.
 * - 이미지별 실패는 그 슬롯에만 표시하고 그 장만 다시 한다. 거부(verify 413·415·422·중복)는 같은 바이트면 같은 결과라 다른 파일을 고른다
 * - 서명 URL 만료(expires_at, 참고값)가 지났거나 Storage가 토큰을 거부하면 URL을 한 번 다시 받는다
 * - 취소는 진행 중인 PUT·요청을 끊고 POST cancel
 * - 상세 화면에서 이어 올리기: 서버의 PENDING 슬롯은 먼저 원본이 있는지 알아보고(PUT 뒤 verify 전에 끊긴 장은 확인만), 없으면 파일을 고르게 한다
 * - 슬롯 처리는 컨트롤러 전체 대기열 하나로 동시 2장까지, 한 슬롯은 한 번에 하나
 */
import type { ApiErrorBody } from "@/lib/admin/api";
import {
  checkFile,
  errorType,
  isRejectionType,
  isTrustedUploadUrl,
  newIdempotencyKey,
  ticketExpired,
  type FileProblem,
  type RejectionType,
  type UploadContentType,
} from "@/lib/admin/collections";
import type { CallResult, CollectionsApi, PutFile, PutResult } from "@/lib/admin/collections-client";
import type { AdminCollection, CollectionType, CollectionUpload } from "@/lib/admin/collections-types";

export type SlotFailure =
  /** 브라우저 쪽 확인(안내용)에서 걸림 */
  | { kind: "local"; problem: FileProblem }
  /** 서버(또는 Storage 크기 한도)가 이 파일을 거부. 다른 파일을 골라야 한다 */
  | { kind: "rejected"; type: RejectionType; existingCollectionId?: string }
  /** 업로드 실패(네트워크·Storage 오류·URL 발급 실패). 같은 파일로 다시 */
  | { kind: "upload_failed" }
  /** 올라갔지만 확인 요청이 실패(503·네트워크). 다시 확인만 하면 된다 */
  | { kind: "verify_failed" }
  /** 이어 올리기에서 이 장이 서버에 올라가 있는지 알아보지 못함. 다시 알아본다 */
  | { kind: "check_failed" }
  /** 받은 업로드 주소가 이 앱의 Storage 출처가 아님(올리지 않음) */
  | { kind: "untrusted_url" }
  /**
   * 다른 화면(또는 출처를 알 수 없는 업로드)이 그사이 이 장의 사진을 바꿨다(attempt_mismatch·모르는 PUT 충돌).
   * 자동으로 다시 확인·확정하지 않는다. 관리자가 사진을 다시 골라야 한다(고르면 replace)
   */
  | { kind: "conflict" };

export type SlotState =
  | { kind: "needs_file" }
  /** 이어 올리기: 서버에 이 장의 원본이 있는지 알아보는 중 */
  | { kind: "checking" }
  /** 이어 올리기: 앞에서 올린 원본이 서버에 있다(확인 전). 그 원본으로 확인할지, 다른 사진으로 바꿀지 관리자가 고른다 */
  | { kind: "on_server" }
  | { kind: "ready" }
  | { kind: "uploading"; loaded: number; total: number }
  | { kind: "verifying" }
  | { kind: "verified" }
  | { kind: "failed"; failure: SlotFailure };

export type Slot = {
  position: number;
  imageId: string | null;
  file: Blob | null;
  contentType: UploadContentType | null;
  ticket: CollectionUpload | null;
  /** Storage에 이 슬롯의 현재 경로로 올라갔다(verify만 남음) */
  uploaded: boolean;
  /** 다음 URL 발급은 replace=true(사용자가 이 장에 새 파일을 골랐다 → 서버의 옛 원본을 지우고 새 경로로) */
  replace: boolean;
  /**
   * 이 화면이 알고 있는 이 장의 업로드 시도(attempt_id). verify·replace에 그대로 보낸다.
   * 서버의 현재 시도와 다르면(다른 화면이 바꿈) 서버가 409 attempt_mismatch로 막고, 이 화면은 멈춘다. null = 모름(다시 알아봐야 함)
   */
  attemptId: string | null;
  /**
   * 이 화면이 이 시도로 PUT을 성공시켰고(2xx를 받았고) 그 시도를 이 화면이 verify했다.
   * 자동 verify·자동 finalize는 이런 장만이다(claude-main 원칙). 그 밖의 확인된 장은 관리자가 서버 사진을 보고 '완료하기'
   */
  own: boolean;
  /** 이 화면이 PUT을 성공시킨(2xx) 시도. 이 시도의 원본만 이 화면의 파일이라고 안다 */
  putAttemptId: string | null;
  /**
   * 서버에 이미 있던 원본으로 확인했다(이 화면에서 고른 파일과 같다고 보장할 수 없음).
   * 화면은 로컬 미리보기 대신 서버 보기용 이미지를 보여 주고 그렇다고 알린다.
   */
  serverCopy: boolean;
  state: SlotState;
};

export type Phase = "selecting" | "creating" | "uploading" | "finalizing" | "done" | "cancelling" | "cancelled" | "stale";

export type MachineNotice =
  | { kind: "create_failed"; reason: "store_missing" | "store_inactive" | "unavailable" | "invalid" }
  | { kind: "finalize_failed" }
  | { kind: "cancel_failed" }
  | { kind: "unauthenticated" };

export type MachineState = {
  phase: Phase;
  collectionId: string | null;
  collectionType: CollectionType | null;
  storeId: string | null;
  slots: Slot[];
  notice: MachineNotice | null;
  /** 생성 요청 멱등 키. 같은 입력(같은 파일)으로 다시 보내면 같은 키(네트워크 오류 뒤 중복 생성 방지) */
  idempotencyKey: string | null;
  collection: AdminCollection | null;
  /** 취소 응답의 Storage 삭제 결과. true = 지움, false = 취소는 됐지만 아직 못 지움(나중에 정리), null = 모름 */
  objectsDeleted: boolean | null;
};

export type MachineDeps = {
  api: CollectionsApi;
  put: PutFile;
  now: () => number;
  storageOrigin: string | null;
  concurrency?: number;
  newKey?: () => string;
  /** verify 503 VERIFY_BUSY 뒤 기다리기(테스트에서 바꾼다) */
  sleep?: (ms: number, signal: AbortSignal) => Promise<void>;
};

const EMPTY: MachineState = {
  phase: "selecting",
  collectionId: null,
  collectionType: null,
  storeId: null,
  slots: [],
  notice: null,
  idempotencyKey: null,
  collection: null,
  objectsDeleted: null,
};

/** 서버 디코드 차례를 못 얻은 verify(503 VERIFY_BUSY, Retry-After 5초)를 다시 부르는 횟수 */
const VERIFY_BUSY_RETRIES = 2;
const VERIFY_BUSY_WAIT_MS = 5000;

function isAbort(error: unknown): boolean {
  return error instanceof DOMException ? error.name === "AbortError" || error.name === "TimeoutError" : (error as { name?: string })?.name === "AbortError";
}

function isStale(result: Extract<CallResult<unknown>, { ok: false }>): boolean {
  return result.status === 404 || (result.status === 409 && errorType(result.error) === "not_uploading");
}

function defaultSleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) return reject(signal.reason ?? new DOMException("aborted", "AbortError"));
    const timer = setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        reject(signal.reason ?? new DOMException("aborted", "AbortError"));
      },
      { once: true },
    );
  });
}

/** 슬롯 작업 하나의 실행 맥락. 취소·화면 이탈로 세대가 바뀌면 그 뒤 결과는 버린다(새 신호로 이어 가지 않는다). */
type Run = { generation: number; signal: AbortSignal };

const blankSlot = (position: number): Omit<Slot, "state"> => ({
  position,
  imageId: null,
  file: null,
  contentType: null,
  ticket: null,
  uploaded: false,
  replace: false,
  serverCopy: false,
  attemptId: null,
  putAttemptId: null,
  own: false,
});

export class UploadController {
  private state: MachineState;
  private readonly listeners = new Set<() => void>();
  private abort = new AbortController();
  private readonly deps: Required<MachineDeps>;
  /** 마지막 생성 시도의 입력(같은 파일 객체·유형·마트면 같은 멱등 키) */
  private attempt: { collectionType: CollectionType; storeId: string; files: Blob[] } | null = null;

  // 컨트롤러 전체에 하나뿐인 슬롯 대기열(동시 처리 상한 concurrency, 한 슬롯은 한 번에 하나)
  private queue: number[] = [];
  /** 진행 중인 슬롯 → 그 작업의 세대. 현재 세대만 상한·중복 판단에 센다 */
  private readonly active = new Map<number, number>();
  private generation = 0;
  private idleWaiters: (() => void)[] = [];
  private settling: Promise<void> | null = null;

  constructor(deps: MachineDeps, initial: MachineState = EMPTY) {
    this.deps = { concurrency: 2, newKey: newIdempotencyKey, sleep: defaultSleep, ...deps };
    this.state = initial;
  }

  /**
   * 상세 화면에서 이어 올리기. VERIFIED는 끝, 거부 기록이 있는 PENDING은 다른 파일을 고르게 한다.
   * 나머지 PENDING은 먼저 서버에 원본이 있는지 알아본다(resume): PUT 뒤 verify 전에 끊긴 장은 다시 올리지 않고 확인만 한다.
   */
  static forExisting(deps: MachineDeps, collection: AdminCollection): UploadController {
    const slots: Slot[] = (collection.images ?? []).map((image) => ({
      ...blankSlot(image.position),
      imageId: image.id,
      uploaded: image.status === "VERIFIED",
      state:
        image.status === "VERIFIED"
          ? { kind: "verified" }
          : isRejectionType(image.last_rejection)
            ? { kind: "failed", failure: { kind: "rejected", type: image.last_rejection } }
            : { kind: "checking" },
    }));
    const phase: Phase = collection.status === "UPLOADING" ? "uploading" : collection.status === "UPLOADED" ? "done" : "cancelled";
    return new UploadController(deps, {
      ...EMPTY,
      phase,
      collectionId: collection.id,
      collectionType: collection.collection_type,
      storeId: collection.store_id,
      slots,
      collection,
    });
  }

  getState = (): MachineState => this.state;

  private currentPhase(): Phase {
    return this.state.phase;
  }

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  private set(update: Partial<MachineState>) {
    this.state = { ...this.state, ...update };
    for (const listener of this.listeners) listener();
  }

  private setSlot(position: number, update: Partial<Slot>) {
    this.set({ slots: this.state.slots.map((slot) => (slot.position === position ? { ...slot, ...update } : slot)) });
  }

  private slot(position: number): Slot | undefined {
    return this.state.slots.find((slot) => slot.position === position);
  }

  private fail(position: number, failure: SlotFailure, extra: Partial<Slot> = {}) {
    this.setSlot(position, { ...extra, state: { kind: "failed", failure } });
  }

  private unauthenticated() {
    this.set({ notice: { kind: "unauthenticated" } });
  }

  // ───────────────────────────── 생성 ─────────────────────────────

  /** 유형·마트·파일로 수집을 만들고 올리기 시작한다. 파일별 확인에 걸린 게 있으면 만들지 않는다. */
  async start(input: { collectionType: CollectionType; storeId: string; files: (Blob & { name: string })[] }): Promise<void> {
    if (this.state.phase !== "selecting") return;
    const checks = input.files.map((file) => checkFile({ name: file.name, size: file.size, type: file.type }));
    const slots: Slot[] = input.files.map((file, index) => {
      const check = checks[index]!;
      return {
        ...blankSlot(index + 1),
        file,
        contentType: check.ok ? check.contentType : null,
        state: check.ok ? { kind: "ready" } : { kind: "failed", failure: { kind: "local", problem: check.problem } },
      };
    });
    if (checks.some((check) => !check.ok) || slots.length === 0 || slots.length > 10) {
      this.set({ slots });
      return;
    }

    // 같은 입력(같은 파일 객체)으로 다시 보내면 같은 키(201 하나만), 입력이 바뀌면 새 키(다른 본문·같은 키는 409).
    // 같은 파일일 때만 키를 다시 쓰므로, 같은 키 재요청에서 서버에 이미 올라간 원본은 이 파일들이다
    const previous = this.attempt;
    const same =
      previous !== null &&
      previous.collectionType === input.collectionType &&
      previous.storeId === input.storeId &&
      previous.files.length === input.files.length &&
      previous.files.every((file, index) => file === input.files[index]);
    const idempotencyKey = same && this.state.idempotencyKey ? this.state.idempotencyKey : this.deps.newKey();
    this.attempt = { collectionType: input.collectionType, storeId: input.storeId, files: [...input.files] };
    this.set({ phase: "creating", notice: null, slots, idempotencyKey, collectionType: input.collectionType, storeId: input.storeId });

    let result: Awaited<ReturnType<CollectionsApi["create"]>>;
    try {
      result = await this.deps.api.create(
        { collection_type: input.collectionType, store_id: input.storeId, image_count: slots.length, idempotency_key: idempotencyKey },
        this.abort.signal,
      );
    } catch (error) {
      if (!isAbort(error)) throw error;
      this.set({ phase: "selecting" });
      return;
    }
    if (!result.ok) {
      this.set({ phase: "selecting", notice: this.createFailure(result.status, result.error) });
      if (result.status === 409 && errorType(result.error) === "idempotency_mismatch") {
        this.attempt = null;
        this.set({ idempotencyKey: null });
      }
      return;
    }

    const { collection, uploads } = result.data;
    const images = collection.images ?? [];
    if (images.length !== slots.length) {
      this.set({ phase: "selecting", notice: { kind: "create_failed", reason: "invalid" } });
      return;
    }
    this.set({
      phase: "uploading",
      collectionId: collection.id,
      collection,
      slots: slots.map((slot) => {
        const image = images.find((entry) => entry.position === slot.position);
        const ticket = uploads.find((upload) => upload.image_id === image?.id) ?? null;
        // 같은 키 재요청: 이 화면이 확인하지 않은 VERIFIED 장 → 서버 사진으로 보이고 자동 완료하지 않는다
        if (image?.status === "VERIFIED") return { ...slot, imageId: image.id, ticket: null, uploaded: true, file: null, contentType: null, state: { kind: "verified" } };
        // uploaded=true인데 이 화면은 이 시도로 PUT한 적이 없다(앞 응답 유실 사이 다른 화면이 올렸을 수 있음) → 관리자가 고른다
        const attemptId = ticket?.attempt_id ?? null;
        if (ticket?.uploaded) return { ...slot, imageId: image?.id ?? null, ticket: null, uploaded: false, file: null, contentType: null, attemptId, state: { kind: "on_server" } };
        return { ...slot, imageId: image?.id ?? null, ticket, attemptId };
      }),
    });
    await this.schedule(this.state.slots.filter((slot) => slot.state.kind === "ready").map((slot) => slot.position));
  }

  private createFailure(status: number | null, error: ApiErrorBody | null): MachineNotice {
    if (status === 401) return { kind: "unauthenticated" };
    const type = errorType(error);
    if (status === 422 && type === "inactive") return { kind: "create_failed", reason: "store_inactive" };
    if (status === 422 && type === "missing") return { kind: "create_failed", reason: "store_missing" };
    if (status === 422 || status === 400) return { kind: "create_failed", reason: "invalid" };
    return { kind: "create_failed", reason: "unavailable" };
  }

  // ───────────────────────────── 대기열 ─────────────────────────────

  /** 슬롯을 컨트롤러 전체 대기열에 넣는다(이미 대기·진행 중이면 그대로). 대기열이 빌 때(확정 시도까지) 끝나는 Promise. */
  private schedule(positions: number[]): Promise<void> {
    for (const position of positions) {
      if (this.active.get(position) !== this.generation && !this.queue.includes(position)) this.queue.push(position);
    }
    const idle = new Promise<void>((resolve) => this.idleWaiters.push(resolve));
    this.pump();
    return idle;
  }

  private runningCount(): number {
    let count = 0;
    for (const generation of this.active.values()) if (generation === this.generation) count += 1;
    return count;
  }

  private pump() {
    while (this.runningCount() < this.deps.concurrency && this.queue.length > 0) {
      const position = this.queue.shift()!;
      const run: Run = { generation: this.generation, signal: this.abort.signal };
      this.active.set(position, run.generation);
      void this.runSlot(position, run).finally(() => {
        if (this.active.get(position) === run.generation) this.active.delete(position);
        this.pump();
      });
    }
    if (this.runningCount() === 0 && this.queue.length === 0) this.settle();
  }

  /** 대기열이 비었다: 모두 확인됐으면 확정하고 기다리던 호출을 깨운다(확정이 진행 중이면 그 끝에서 깨운다). */
  private settle() {
    if (this.settling) return;
    this.settling = (async () => {
      try {
        await this.maybeFinalize();
      } finally {
        this.settling = null;
      }
      if (this.runningCount() !== 0 || this.queue.length !== 0) return;
      const waiters = this.idleWaiters;
      this.idleWaiters = [];
      for (const resolve of waiters) resolve();
    })();
  }

  /** 진행 중인 작업을 끊고 세대를 바꾼다. 끊긴 장은 다시 할 수 있는 상태로 돌린다(restore). */
  private interrupt(restore: (slot: Slot) => SlotState) {
    // 끊기는 장: 진행 중(아직 URL을 기다리느라 ready인 장 포함)이거나 대기열에서 차례를 기다리던 장
    const touched = new Set(this.queue);
    for (const [position, generation] of this.active) if (generation === this.generation) touched.add(position);
    this.abort.abort();
    this.abort = new AbortController();
    this.generation += 1;
    this.queue = [];
    this.set({
      slots: this.state.slots.map((slot) =>
        touched.has(slot.position) || slot.state.kind === "uploading" || slot.state.kind === "verifying" || slot.state.kind === "checking"
          ? { ...slot, state: restore(slot) }
          : slot,
      ),
    });
  }

  private alive(run: Run): boolean {
    return run.generation === this.generation && !run.signal.aborted;
  }

  /** 한 장: 이어 올리기 확인(checking) 또는 (필요하면) URL 발급 → PUT → verify. 끊기면(취소·이탈) 조용히 멈춘다. */
  private async runSlot(position: number, run: Run): Promise<void> {
    try {
      const slot = this.slot(position);
      if (slot?.state.kind === "checking") await this.check(position, run);
      else if (slot?.state.kind === "ready") await this.uploadAndVerify(position, run);
    } catch (error) {
      if (isAbort(error) || !this.alive(run)) return;
      this.fail(position, { kind: "upload_failed" });
    }
  }

  // ───────────────────────────── 이어 올리기 ─────────────────────────────

  /** 상세 화면이 열리면 부른다: 확인 전 장마다 서버에 원본이 있는지 알아보고, 다 확인돼 있으면 확정한다. */
  resume(): Promise<void> {
    if (this.state.phase !== "uploading") return Promise.resolve();
    return this.schedule(this.state.slots.filter((slot) => slot.state.kind === "checking" || slot.state.kind === "ready").map((slot) => slot.position));
  }

  /** upload-url(replace 없음)로 이 장의 현재 시도를 읽는다. 원본이 있으면 관리자가 고르게(on_server), 없으면 사진을 고르게. */
  private async check(position: number, run: Run): Promise<void> {
    const { collectionId } = this.state;
    const slot = this.slot(position);
    if (this.state.phase !== "uploading" || !collectionId || !slot?.imageId) return;
    const result = await this.deps.api.uploadUrl(collectionId, slot.imageId, { replace: false }, run.signal);
    if (!this.alive(run)) return;
    if (result.ok) {
      const attemptId = result.data.attempt_id;
      if (result.data.uploaded) this.setSlot(position, { state: { kind: "on_server" }, ticket: null, attemptId });
      else this.setSlot(position, { state: { kind: "needs_file" }, ticket: result.data, attemptId });
      return;
    }
    if (result.status === 401) {
      this.fail(position, { kind: "check_failed" });
      return this.unauthenticated();
    }
    if (isStale(result)) return this.markStale();
    // 화면을 연 뒤 서버에서 이미 VERIFIED가 됐다(다른 화면의 확인 또는 사라진 verify 응답) → 확인된 장으로 보이되 자동 완료는 하지 않는다
    if (result.status === 409 && errorType(result.error) === "already_verified") {
      this.setSlot(position, { state: { kind: "verified" }, uploaded: true, serverCopy: false, own: false, file: null, contentType: null });
      return;
    }
    this.fail(position, { kind: "check_failed" });
  }

  /** 서버에 있던 원본(알아본 그 시도)으로 이 장을 확인한다(관리자가 고름). 그사이 시도가 바뀌었으면 서버가 막는다. */
  async confirmServerCopy(position: number): Promise<void> {
    const slot = this.slot(position);
    if (this.state.phase !== "uploading" || slot?.state.kind !== "on_server" || !slot.attemptId) return;
    this.setSlot(position, { uploaded: true, serverCopy: true, file: null, contentType: null, state: { kind: "ready" } });
    await this.schedule([position]);
  }

  /** 이 시도 경로에 원본이 있지만 이 화면이 올린 것인지 모른다: 자동 확인하지 않고 관리자가 고르게(올라간 사진으로 확인 / 다른 사진 고르기). */
  private unknownOnServer(position: number, attemptId: string) {
    this.setSlot(position, { state: { kind: "on_server" }, uploaded: false, ticket: null, attemptId, file: null, contentType: null, serverCopy: false, own: false });
  }

  /** 시도가 바뀐 것을 알았다: 멈추고 관리자가 사진을 다시 고르게 한다(자동 재확인·확정 없음). */
  private conflict(position: number) {
    this.fail(position, { kind: "conflict" }, { uploaded: false, ticket: null, attemptId: null, putAttemptId: null, serverCopy: false });
  }

  // ───────────────────────────── 올리기·확인 ─────────────────────────────

  private async uploadAndVerify(position: number, run: Run, reuploadAllowed = true): Promise<void> {
    if (this.state.phase !== "uploading" || !this.state.collectionId) return;
    const collectionId = this.state.collectionId;
    const slot = this.slot(position);
    if (!slot || !slot.imageId) return;

    if (!slot.uploaded) {
      if (!slot.file || !slot.contentType) return this.setSlot(position, { state: { kind: "needs_file" } });
      const uploaded = await this.put(collectionId, slot, run);
      if (!uploaded || !this.alive(run)) return;
    }
    const attemptId = this.slot(position)?.attemptId;
    if (!attemptId) return this.conflict(position);

    this.setSlot(position, { state: { kind: "verifying" } });
    let result: CallResult<unknown>;
    for (let attempt = 0; ; attempt += 1) {
      result = await this.deps.api.verify(collectionId, slot.imageId, attemptId, run.signal);
      if (!this.alive(run)) return;
      const busy = !result.ok && result.status === 503 && result.error?.code === "VERIFY_BUSY";
      if (!busy || attempt >= VERIFY_BUSY_RETRIES) break;
      await this.deps.sleep(VERIFY_BUSY_WAIT_MS, run.signal);
      if (!this.alive(run)) return;
    }
    if (result.ok) {
      // 이 화면이 PUT을 성공시킨 그 시도를 확인했으면 '내 장'(자동 완료 대상)
      const own = this.slot(position)?.putAttemptId === attemptId && !this.slot(position)?.serverCopy;
      this.setSlot(position, { state: { kind: "verified" }, ticket: null, uploaded: true, own });
      return;
    }
    if (result.status === 401) {
      this.fail(position, { kind: "verify_failed" });
      return this.unauthenticated();
    }
    if (isStale(result)) return this.markStale();
    const type = errorType(result.error);
    // 다른 화면이 그사이 이 장의 시도를 바꿨다 → 자동으로 현재 시도를 다시 확인하지 않는다(관리자가 고르지 않은 사진이 확정될 수 있다)
    if (result.status === 409 && type === "attempt_mismatch") return this.conflict(position);
    if (result.status === 409 && type === "not_uploaded") {
      // 이 시도의 경로에 객체가 없다 → 이 화면이 고른 파일이 있으면 같은 시도로 한 번 다시 올린다. 없으면 사진을 고르게
      this.setSlot(position, { uploaded: false, ticket: null, serverCopy: false });
      if (reuploadAllowed && this.slot(position)?.file) return this.uploadAndVerify(position, run, false);
      return this.slot(position)?.file ? this.fail(position, { kind: "upload_failed" }) : this.setSlot(position, { state: { kind: "needs_file" } });
    }
    if (isRejectionType(type)) {
      // 서버가 원본을 지우고 시도를 바꿨다 → 기존 URL·시도는 못 쓴다. 다른 파일을 골라야 한다(고르면 replace)
      const existingCollectionId = result.error?.details[0]?.existingCollectionId;
      return this.fail(
        position,
        { kind: "rejected", type, ...(existingCollectionId ? { existingCollectionId } : {}) },
        { ticket: null, uploaded: false, serverCopy: false, attemptId: null, putAttemptId: null },
      );
    }
    if (result.status === 409 && type === "already_verified") {
      this.setSlot(position, { state: { kind: "verified" }, uploaded: true });
      return;
    }
    this.fail(position, { kind: "verify_failed" });
  }

  /** URL 확인 → PUT. 이 화면의 파일이 이 장의 시도 경로에 올라갔으면 true. 실패·충돌은 슬롯에 기록하고 false. */
  private async put(collectionId: string, slot: Slot, run: Run): Promise<boolean> {
    const { position } = slot;
    let ticket = this.slot(position)?.ticket ?? null;
    let refreshed = false;
    for (;;) {
      if (!ticket?.upload_url || ticketExpired(ticket.expires_at, this.deps.now())) {
        const known = this.slot(position)?.attemptId ?? null;
        const replacing = this.slot(position)?.replace ?? false;
        const issued = await this.issue(collectionId, position, run);
        if (!issued) return false;
        // replace 없이 다시 받은 URL이 다른 시도면 다른 화면이 바꾼 것 → 이 파일을 올리지 않고 멈춘다
        if (!replacing && known !== null && issued.attempt_id !== known) {
          this.conflict(position);
          return false;
        }
        if (issued.uploaded || !issued.upload_url) {
          // 이 시도 경로에 원본이 이미 있다: 이 화면이 이 시도로 PUT을 성공시켰으면 내 파일 → 확인만. 아니면 출처를 모른다 → 관리자가 고른다
          if (this.slot(position)?.putAttemptId === issued.attempt_id) {
            this.setSlot(position, { uploaded: true, ticket: null, attemptId: issued.attempt_id });
            return true;
          }
          this.unknownOnServer(position, issued.attempt_id);
          return false;
        }
        ticket = issued;
        refreshed = true;
        this.setSlot(position, { attemptId: issued.attempt_id });
      }
      const uploadUrl = ticket.upload_url;
      if (uploadUrl === null || !isTrustedUploadUrl(uploadUrl, this.deps.storageOrigin)) {
        this.fail(position, { kind: "untrusted_url" }, { ticket: null });
        return false;
      }
      const total = slot.file!.size;
      this.setSlot(position, { ticket, state: { kind: "uploading", loaded: 0, total } });
      const result = await this.deps.put(
        uploadUrl,
        slot.file!,
        slot.contentType!,
        (loaded, size) => {
          const current = this.slot(position);
          if (this.alive(run) && current?.state.kind === "uploading") this.setSlot(position, { state: { kind: "uploading", loaded, total: size || total } });
        },
        run.signal,
      );
      if (!this.alive(run)) return false;
      const outcome = classifyPut(result);
      if (outcome === "uploaded") {
        this.setSlot(position, { uploaded: true, putAttemptId: ticket.attempt_id });
        return true;
      }
      if (outcome === "exists") {
        // 같은 시도 경로에 이미 객체가 있다. 이 화면은 그 PUT의 성공을 모른다(앞선 응답 유실이었더라도) → 관리자가 고른다
        this.unknownOnServer(position, ticket.attempt_id);
        return false;
      }
      if (outcome === "too_large" || outcome === "bad_type") {
        this.fail(position, { kind: "rejected", type: outcome === "too_large" ? "file_too_large" : "unsupported_format" });
        return false;
      }
      // 토큰 만료·변조 → URL을 한 번 다시 받아 본다
      if (outcome === "token" && !refreshed) {
        ticket = null;
        continue;
      }
      this.fail(position, { kind: "upload_failed" }, { ticket: outcome === "network" ? ticket : null });
      return false;
    }
  }

  /**
   * 업로드 URL 발급. 사용자가 새 파일을 골랐으면 replace=true + 지금 알고 있는 시도(attempt_id).
   * 시도를 모르면(충돌 뒤 등) 먼저 현재 시도를 읽어 그 시도를 바꾼다 — 사용자가 새 파일을 골랐을 때만이다.
   */
  private async issue(collectionId: string, position: number, run: Run): Promise<CollectionUpload | null> {
    const slot = this.slot(position)!;
    const replace = slot.replace;
    let known = slot.attemptId;
    if (replace && known === null) {
      const current = await this.deps.api.uploadUrl(collectionId, slot.imageId!, { replace: false }, run.signal);
      if (!this.alive(run)) return null;
      if (!current.ok) return this.issueFailed(position, current);
      known = current.data.attempt_id;
    }
    const result = await this.deps.api.uploadUrl(collectionId, slot.imageId!, replace ? { replace: true, attemptId: known! } : { replace: false }, run.signal);
    if (!this.alive(run)) return null;
    if (result.ok) {
      if (replace) this.setSlot(position, { replace: false, attemptId: result.data.attempt_id, putAttemptId: null });
      return result.data;
    }
    return this.issueFailed(position, result);
  }

  private issueFailed(position: number, result: Extract<CallResult<unknown>, { ok: false }>): null {
    if (result.status === 401) {
      this.fail(position, { kind: "upload_failed" });
      this.unauthenticated();
      return null;
    }
    if (isStale(result)) {
      this.markStale();
      return null;
    }
    const type = errorType(result.error);
    // 동시 replace에서 졌다(다른 화면이 먼저 바꿈) → 멈추고 다시 고르게
    if (result.status === 409 && type === "attempt_mismatch") {
      this.conflict(position);
      return null;
    }
    // 이 장은 다른 화면에서 이미 확인됐다(이 화면이 고른 파일은 올리지 않음) → 서버 사진을 보여 주고 자동 완료는 하지 않는다
    if (result.status === 409 && type === "already_verified") {
      this.setSlot(position, { state: { kind: "verified" }, uploaded: true, ticket: null, serverCopy: false, own: false, file: null, contentType: null });
      return null;
    }
    this.fail(position, { kind: "upload_failed" });
    return null;
  }

  private markStale() {
    if (this.state.phase === "uploading" || this.state.phase === "finalizing") this.set({ phase: "stale" });
  }

  /** 실패한 장을 같은 파일로 다시(업로드 실패·확인 실패·URL 문제), 또는 서버 상태를 다시 알아본다(check_failed). */
  async retry(position: number): Promise<void> {
    const slot = this.slot(position);
    if (this.state.phase !== "uploading" || !slot || slot.state.kind !== "failed") return;
    const { failure } = slot.state;
    if (failure.kind === "check_failed") {
      this.setSlot(position, { state: { kind: "checking" } });
    } else {
      // 거부·충돌은 같은 바이트·같은 시도로 다시 해도 같다 → 다른 사진을 고르게
      if (failure.kind === "local" || failure.kind === "rejected" || failure.kind === "conflict") return;
      if (!slot.file && !slot.uploaded) return;
      this.setSlot(position, { state: { kind: "ready" } });
    }
    await this.schedule([position]);
  }

  /**
   * 이 장에 다른 파일(또는 이어 올리기에서 처음 고른 파일)을 넣고 올린다. 파일 이름은 확장자 판단에만 쓴다.
   * 수집이 만들어진 뒤라면 URL을 replace=true로 받아 서버의 옛 원본(있다면)을 지우고 새 경로에 올린다
   * → 서버가 확인하는 파일 = 마지막으로 고른 파일.
   */
  async replaceFile(position: number, file: Blob & { name: string }): Promise<void> {
    const slot = this.slot(position);
    if (!slot) return;
    const { kind } = slot.state;
    if (kind === "verified" || kind === "uploading" || kind === "verifying" || kind === "checking") return;
    if (this.active.get(position) === this.generation || this.queue.includes(position)) return;
    const check = checkFile({ name: file.name, size: file.size, type: file.type });
    if (!check.ok) {
      this.setSlot(position, { file, contentType: null, state: { kind: "failed", failure: { kind: "local", problem: check.problem } } });
      return;
    }
    this.setSlot(position, {
      file,
      contentType: check.contentType,
      uploaded: false,
      serverCopy: false,
      ticket: null,
      putAttemptId: null,
      replace: slot.imageId !== null,
      state: { kind: "ready" },
    });
    if (this.state.phase !== "uploading") return;
    await this.schedule([position]);
  }

  // ───────────────────────────── 확정·취소 ─────────────────────────────

  private async maybeFinalize(): Promise<void> {
    const { phase, collectionId, slots } = this.state;
    if (phase !== "uploading" || !collectionId || slots.length === 0) return;
    if (!slots.every((slot) => slot.state.kind === "verified")) return;
    // 자동 완료는 모든 장이 '이 화면이 PUT을 성공시키고 그 시도를 확인한 장'일 때만. 아니면 관리자가 서버 사진을 보고 '완료하기'
    if (!slots.every((slot) => slot.own)) return;
    await this.finalize();
  }

  /** 모두 확인되면 자동으로 부른다. 실패하면 화면의 '완료' 버튼으로 다시. */
  async finalize(): Promise<void> {
    const { collectionId } = this.state;
    if (this.state.phase !== "uploading" || !collectionId) return;
    this.set({ phase: "finalizing", notice: null });
    let result: Awaited<ReturnType<CollectionsApi["finalize"]>>;
    try {
      result = await this.deps.api.finalize(collectionId, this.abort.signal);
    } catch (error) {
      if (!isAbort(error)) throw error;
      if (this.currentPhase() === "finalizing") this.set({ phase: "uploading" });
      return;
    }
    // 기다리는 사이 취소됐으면(cancel) 결과를 덮어쓰지 않는다
    if (this.currentPhase() !== "finalizing") return;
    if (result.ok) {
      this.set({ phase: "done", collection: result.data });
      return;
    }
    if (result.status === 401) return this.set({ phase: "uploading", notice: { kind: "unauthenticated" } });
    if (isStale(result)) return this.set({ phase: "stale" });
    const pending = result.status === 409 && errorType(result.error) === "images_not_verified" ? (result.error?.details[0]?.imageIds ?? []) : [];
    this.set({
      phase: "uploading",
      notice: { kind: "finalize_failed" },
      slots: this.state.slots.map((slot) =>
        slot.imageId && pending.includes(slot.imageId)
          ? { ...slot, uploaded: false, ticket: null, serverCopy: false, state: slot.file ? { kind: "failed", failure: { kind: "upload_failed" } } : { kind: "checking" } }
          : slot,
      ),
    });
    // 파일 없는 장은 서버 상태를 다시 알아본다
    if (this.state.slots.some((slot) => slot.state.kind === "checking")) void this.resume();
  }

  /** 진행 중인 PUT·요청을 끊고 수집을 취소한다(UPLOADING만). */
  async cancel(): Promise<void> {
    const { collectionId, phase } = this.state;
    if (!collectionId || (phase !== "uploading" && phase !== "finalizing")) return;
    this.set({ phase: "cancelling", notice: null });
    // 끊긴 장·차례를 기다리던 장: 취소가 실패하면 화면의 버튼으로 다시 할 수 있게
    // (올라갔으면 확인만, 아니면 같은 파일로 다시, 알아보던 장은 다시 알아보기)
    this.interrupt((slot) => ({
      kind: "failed",
      failure: slot.state.kind === "checking" ? { kind: "check_failed" } : slot.uploaded ? { kind: "verify_failed" } : { kind: "upload_failed" },
    }));
    const result = await this.deps.api.cancel(collectionId, this.abort.signal);
    if (result.ok) {
      this.set({ phase: "cancelled", collection: result.data, objectsDeleted: result.data.objects_deleted });
      return;
    }
    if (result.status === 409 && errorType(result.error) === "not_uploading") return this.set({ phase: "stale" });
    this.set({ phase: "uploading", notice: result.status === 401 ? { kind: "unauthenticated" } : { kind: "cancel_failed" } });
  }

  /**
   * 화면을 떠날 때: 진행 중인 요청을 끊는다(수집은 UPLOADING으로 남고 상세에서 이어 올린다).
   * 개발 모드 StrictMode의 가짜 언마운트 뒤에도 이어 갈 수 있게 끊긴 장은 처음 상태로 돌린다(resume이 다시 시작).
   */
  abortInFlight() {
    this.interrupt((slot) => (slot.state.kind === "checking" ? { kind: "checking" } : { kind: "ready" }));
  }

  /** 지금 진행 중인 작업이 있는지(페이지를 떠날 때 경고용). */
  busy(): boolean {
    const { phase, slots } = this.state;
    return (
      phase === "creating" ||
      phase === "finalizing" ||
      phase === "cancelling" ||
      slots.some((slot) => slot.state.kind === "uploading" || slot.state.kind === "verifying" || slot.state.kind === "checking")
    );
  }
}

export type PutOutcome = "uploaded" | "exists" | "too_large" | "bad_type" | "token" | "network" | "failed";

/**
 * Storage PUT 결과 분류. 원인은 오류 본문의 statusCode로 보고, 본문이 없으면 HTTP status로 본다
 * (로컬 storage-api는 실패를 모두 HTTP 400으로 준다. 호스팅은 실제 status를 줄 수 있다 — contract 5.5.2).
 * - 409 이미 객체 있음 → verify / 413 크기 → 거부 / 415 형식 → 거부(재시도 없음)
 * - 400·401·403 토큰 만료·변조 → URL 1회 재발급 / 그 밖 → 같은 파일로 다시
 */
export function classifyPut(result: PutResult): PutOutcome {
  const { status } = result;
  if (status === null) return "network";
  if (status >= 200 && status < 300) return "uploaded";
  const code = result.storageCode ?? status;
  if (code === 409) return "exists";
  if (code === 413) return "too_large";
  if (code === 415) return "bad_type";
  if (code === 400 || code === 401 || code === 403) return "token";
  return "failed";
}

/** 진행률(0~100, 확인 끝난 장 포함). */
export function overallProgress(slots: Slot[]): number {
  if (slots.length === 0) return 0;
  let sum = 0;
  for (const slot of slots) {
    const { state } = slot;
    if (state.kind === "verified") sum += 1;
    else if (state.kind === "verifying") sum += 0.95;
    else if (state.kind === "uploading") sum += state.total > 0 ? 0.9 * Math.min(state.loaded / state.total, 1) : 0;
    else if (slot.uploaded) sum += 0.9;
  }
  return Math.round((sum / slots.length) * 100);
}
