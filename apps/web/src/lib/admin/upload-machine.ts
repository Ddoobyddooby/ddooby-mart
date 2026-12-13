/**
 * 수집 업로드 상태 머신(T11, contract 5.5.1 흐름). React와 떨어진 순수 로직이라 Vitest로 검증한다.
 *
 * 흐름: 생성(POST /admin/collections) → 슬롯마다 [서명 URL 확인·재발급 → Storage PUT(진행률) → verify] → 모두 VERIFIED면 finalize.
 * - 이미지별 실패는 그 슬롯에만 표시하고 그 장만 다시 한다. 거부(verify 413·415·422·중복)는 같은 바이트면 같은 결과라 다른 파일을 고른다
 * - 서명 URL 만료(expires_at, 참고값)가 지났거나 Storage가 토큰을 거부하면 URL을 한 번 다시 받는다
 * - 취소는 진행 중인 PUT·요청을 끊고 POST cancel
 * - 상세 화면에서 이어 올리기: 서버의 PENDING 슬롯은 파일을 다시 고르게 한다(forExisting)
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
  /** 받은 업로드 주소가 이 앱의 Storage 출처가 아님(올리지 않음) */
  | { kind: "untrusted_url" };

export type SlotState =
  | { kind: "needs_file" }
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
  /** 생성 요청 멱등 키. 같은 입력으로 다시 보내면 같은 키(네트워크 오류 뒤 중복 생성 방지) */
  idempotencyKey: string | null;
  attemptSignature: string | null;
  collection: AdminCollection | null;
};

export type MachineDeps = {
  api: CollectionsApi;
  put: PutFile;
  now: () => number;
  storageOrigin: string | null;
  concurrency?: number;
  newKey?: () => string;
};

const EMPTY: MachineState = {
  phase: "selecting",
  collectionId: null,
  collectionType: null,
  storeId: null,
  slots: [],
  notice: null,
  idempotencyKey: null,
  attemptSignature: null,
  collection: null,
};

function isAbort(error: unknown): boolean {
  return error instanceof DOMException ? error.name === "AbortError" || error.name === "TimeoutError" : (error as { name?: string })?.name === "AbortError";
}

function isStale(result: Extract<CallResult<unknown>, { ok: false }>): boolean {
  return result.status === 404 || (result.status === 409 && errorType(result.error) === "not_uploading");
}

export class UploadController {
  private state: MachineState;
  private readonly listeners = new Set<() => void>();
  private abort = new AbortController();
  private readonly deps: Required<MachineDeps>;

  constructor(deps: MachineDeps, initial: MachineState = EMPTY) {
    this.deps = { concurrency: 2, newKey: newIdempotencyKey, ...deps };
    this.state = initial;
  }

  /** 상세 화면에서 이어 올리기: VERIFIED는 끝, PENDING은 파일을 다시 고르게 한다. */
  static forExisting(deps: MachineDeps, collection: AdminCollection): UploadController {
    const slots: Slot[] = (collection.images ?? []).map((image) => ({
      position: image.position,
      imageId: image.id,
      file: null,
      contentType: null,
      ticket: null,
      uploaded: false,
      state:
        image.status === "VERIFIED"
          ? { kind: "verified" }
          : isRejectionType(image.last_rejection)
            ? { kind: "failed", failure: { kind: "rejected", type: image.last_rejection } }
            : { kind: "needs_file" },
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
        position: index + 1,
        imageId: null,
        file,
        contentType: check.ok ? check.contentType : null,
        ticket: null,
        uploaded: false,
        state: check.ok ? { kind: "ready" } : { kind: "failed", failure: { kind: "local", problem: check.problem } },
      };
    });
    if (checks.some((check) => !check.ok) || slots.length === 0 || slots.length > 10) {
      this.set({ slots });
      return;
    }

    // 같은 입력으로 다시 보내면 같은 키(201 하나만), 입력이 바뀌면 새 키(다른 본문·같은 키는 409)
    const signature = JSON.stringify([input.collectionType, input.storeId, slots.length, input.files.map((file) => [file.size, file.type])]);
    const idempotencyKey = this.state.attemptSignature === signature && this.state.idempotencyKey ? this.state.idempotencyKey : this.deps.newKey();
    this.set({ phase: "creating", notice: null, slots, idempotencyKey, attemptSignature: signature, collectionType: input.collectionType, storeId: input.storeId });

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
      if (result.status === 409 && errorType(result.error) === "idempotency_mismatch") this.set({ idempotencyKey: null, attemptSignature: null });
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
        return image?.status === "VERIFIED"
          ? { ...slot, imageId: image.id, ticket: null, uploaded: true, state: { kind: "verified" } }
          : { ...slot, imageId: image?.id ?? null, ticket };
      }),
    });
    await this.runSlots(this.state.slots.filter((slot) => slot.state.kind === "ready").map((slot) => slot.position));
  }

  private createFailure(status: number | null, error: ApiErrorBody | null): MachineNotice {
    if (status === 401) return { kind: "unauthenticated" };
    const type = errorType(error);
    if (status === 422 && type === "inactive") return { kind: "create_failed", reason: "store_inactive" };
    if (status === 422 && type === "missing") return { kind: "create_failed", reason: "store_missing" };
    if (status === 422 || status === 400) return { kind: "create_failed", reason: "invalid" };
    return { kind: "create_failed", reason: "unavailable" };
  }

  // ───────────────────────────── 슬롯 ─────────────────────────────

  private async runSlots(positions: number[]): Promise<void> {
    const queue = [...positions];
    const worker = async () => {
      for (let next = queue.shift(); next !== undefined; next = queue.shift()) await this.runSlot(next);
    };
    await Promise.all(Array.from({ length: Math.min(this.deps.concurrency, queue.length) }, worker));
    await this.maybeFinalize();
  }

  /** 한 장: (필요하면) URL 발급 → PUT → verify. 끊기면(취소) 조용히 멈춘다. */
  private async runSlot(position: number): Promise<void> {
    try {
      await this.uploadAndVerify(position);
    } catch (error) {
      if (!isAbort(error)) throw error;
      // 취소 중 끊긴 슬롯: 취소가 실패하면 cancel()이 이 장을 다시 할 수 있는 상태로 돌린다
    }
  }

  private async uploadAndVerify(position: number, reuploadAllowed = true): Promise<void> {
    if (this.state.phase !== "uploading" || !this.state.collectionId) return;
    const collectionId = this.state.collectionId;
    const slot = this.slot(position);
    if (!slot || !slot.imageId || !slot.file || !slot.contentType) return;

    if (!slot.uploaded) {
      const uploaded = await this.put(collectionId, slot);
      if (!uploaded) return;
    }

    this.setSlot(position, { state: { kind: "verifying" } });
    const result = await this.deps.api.verify(collectionId, slot.imageId, this.abort.signal);
    if (result.ok) {
      this.setSlot(position, { state: { kind: "verified" }, ticket: null, uploaded: true });
      return;
    }
    if (result.status === 401) {
      this.fail(position, { kind: "verify_failed" });
      return this.unauthenticated();
    }
    if (isStale(result)) return this.markStale();
    const type = errorType(result.error);
    if (result.status === 409 && type === "not_uploaded") {
      // Storage에 객체가 없다(업로드가 사라짐) → 같은 파일로 한 번 다시 올린다
      this.setSlot(position, { uploaded: false });
      if (reuploadAllowed) return this.uploadAndVerify(position, false);
      return this.fail(position, { kind: "upload_failed" });
    }
    if (isRejectionType(type)) {
      // 서버가 원본을 지우고 upload_id를 바꿨다 → 기존 URL은 못 쓴다. 다른 파일을 골라야 한다
      const existingCollectionId = result.error?.details[0]?.existingCollectionId;
      return this.fail(position, { kind: "rejected", type, ...(existingCollectionId ? { existingCollectionId } : {}) }, { ticket: null, uploaded: false });
    }
    if (result.status === 409 && type === "already_verified") {
      this.setSlot(position, { state: { kind: "verified" }, uploaded: true });
      return;
    }
    this.fail(position, { kind: "verify_failed" });
  }

  /** URL 확인 → PUT. 성공하면 true. 실패는 슬롯에 기록하고 false. */
  private async put(collectionId: string, slot: Slot): Promise<boolean> {
    const { position } = slot;
    let ticket = slot.ticket;
    let refreshed = false;
    for (;;) {
      if (!ticket || ticketExpired(ticket.expires_at, this.deps.now())) {
        const issued = await this.issue(collectionId, slot);
        if (!issued) return false;
        ticket = issued;
        refreshed = true;
      }
      if (!isTrustedUploadUrl(ticket.upload_url, this.deps.storageOrigin)) {
        this.fail(position, { kind: "untrusted_url" }, { ticket: null });
        return false;
      }
      const total = slot.file!.size;
      this.setSlot(position, { ticket, state: { kind: "uploading", loaded: 0, total } });
      const result = await this.deps.put(
        ticket.upload_url,
        slot.file!,
        slot.contentType!,
        (loaded, size) => {
          const current = this.slot(position);
          if (current?.state.kind === "uploading") this.setSlot(position, { state: { kind: "uploading", loaded, total: size || total } });
        },
        this.abort.signal,
      );
      const outcome = classifyPut(result);
      if (outcome === "uploaded" || outcome === "exists") {
        // exists: 같은 경로에 이미 객체가 있다(앞선 시도가 올라감) → verify로
        this.setSlot(position, { uploaded: true });
        return true;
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

  private async issue(collectionId: string, slot: Slot): Promise<CollectionUpload | null> {
    const result = await this.deps.api.uploadUrl(collectionId, slot.imageId!, this.abort.signal);
    if (result.ok) return result.data;
    if (result.status === 401) {
      this.fail(slot.position, { kind: "upload_failed" });
      this.unauthenticated();
      return null;
    }
    if (isStale(result)) {
      this.markStale();
      return null;
    }
    if (result.status === 409 && errorType(result.error) === "already_verified") {
      this.setSlot(slot.position, { state: { kind: "verified" }, uploaded: true, ticket: null });
      return null;
    }
    this.fail(slot.position, { kind: "upload_failed" });
    return null;
  }

  private markStale() {
    if (this.state.phase === "uploading" || this.state.phase === "finalizing") this.set({ phase: "stale" });
  }

  /** 실패한 장을 같은 파일로 다시(업로드 실패·확인 실패·URL 문제). */
  async retry(position: number): Promise<void> {
    const slot = this.slot(position);
    if (this.state.phase !== "uploading" || !slot || slot.state.kind !== "failed") return;
    const { failure } = slot.state;
    if (failure.kind === "local" || failure.kind === "rejected" || !slot.file) return;
    this.setSlot(position, { state: { kind: "ready" } });
    await this.runSlots([position]);
  }

  /** 이 장에 다른 파일(또는 이어 올리기에서 처음 고른 파일)을 넣고 올린다. 파일 이름은 확장자 판단에만 쓴다. */
  async replaceFile(position: number, file: Blob & { name: string }): Promise<void> {
    const slot = this.slot(position);
    if (!slot || slot.state.kind === "verified" || slot.state.kind === "uploading" || slot.state.kind === "verifying") return;
    // 이미 Storage에 올라간 바이트는 바꿀 수 없다(upsert 없음). 그 장은 다시 확인만 한다
    if (slot.uploaded) return;
    const check = checkFile({ name: file.name, size: file.size, type: file.type });
    if (!check.ok) {
      this.setSlot(position, { file, contentType: null, state: { kind: "failed", failure: { kind: "local", problem: check.problem } } });
      return;
    }
    // 새 바이트: 앞선 업로드(있다면)는 서버가 verify에서 거부·교체했거나 아직 없다. 경로가 이미 차 있으면 PUT이 409 → verify가 판정
    this.setSlot(position, { file, contentType: check.contentType, uploaded: false, state: { kind: "ready" } });
    if (this.state.phase !== "uploading") return;
    await this.runSlots([position]);
  }

  // ───────────────────────────── 확정·취소 ─────────────────────────────

  private async maybeFinalize(): Promise<void> {
    const { phase, collectionId, slots } = this.state;
    if (phase !== "uploading" || !collectionId || slots.length === 0) return;
    if (!slots.every((slot) => slot.state.kind === "verified")) return;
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
          ? { ...slot, uploaded: false, ticket: null, state: slot.file ? { kind: "failed", failure: { kind: "upload_failed" } } : { kind: "needs_file" } }
          : slot,
      ),
    });
  }

  /** 진행 중인 PUT·요청을 끊고 수집을 취소한다(UPLOADING만). */
  async cancel(): Promise<void> {
    const { collectionId, phase } = this.state;
    if (!collectionId || (phase !== "uploading" && phase !== "finalizing")) return;
    this.set({ phase: "cancelling", notice: null });
    this.abort.abort();
    this.abort = new AbortController();
    const result = await this.deps.api.cancel(collectionId, this.abort.signal);
    if (result.ok) {
      this.set({ phase: "cancelled", collection: result.data });
      return;
    }
    if (result.status === 409 && errorType(result.error) === "not_uploading") return this.set({ phase: "stale" });
    // 취소 실패: 끊긴 장은 다시 할 수 있는 상태로
    this.set({
      phase: "uploading",
      notice: result.status === 401 ? { kind: "unauthenticated" } : { kind: "cancel_failed" },
      slots: this.state.slots.map((slot) =>
        slot.state.kind === "uploading" || slot.state.kind === "verifying" ? { ...slot, state: { kind: "failed", failure: slot.uploaded ? { kind: "verify_failed" } : { kind: "upload_failed" } } } : slot,
      ),
    });
  }

  /**
   * 화면을 떠날 때: 진행 중인 요청을 끊는다(수집은 UPLOADING으로 남고 상세에서 이어 올린다).
   * 개발 모드 StrictMode의 가짜 언마운트 뒤에도 쓸 수 있게 새 AbortController로 바꿔 둔다.
   */
  abortInFlight() {
    this.abort.abort();
    this.abort = new AbortController();
  }

  /** 지금 진행 중인 작업이 있는지(페이지를 떠날 때 경고용). */
  busy(): boolean {
    const { phase, slots } = this.state;
    return phase === "creating" || phase === "finalizing" || phase === "cancelling" || slots.some((slot) => slot.state.kind === "uploading" || slot.state.kind === "verifying");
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
