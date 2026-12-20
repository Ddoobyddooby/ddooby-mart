import { describe, expect, it, vi } from "vitest";

import type { ApiErrorBody } from "./api";
import type { CallResult, CollectionsApi, PutFile, PutResult } from "./collections-client";
import type { AdminCollection, AdminCollectionImage, CancelledCollection, CollectionUpload } from "./collections-types";
import { storageCodeOf } from "./collections-client";
import { UploadController, classifyPut, overallProgress, type MachineDeps } from "./upload-machine";

const ORIGIN = "http://127.0.0.1:54321";
const COLLECTION_ID = "11111111-1111-4111-8111-111111111111";
const STORE_ID = "22222222-2222-4222-8222-222222222222";
const imageId = (n: number) => `33333333-3333-4333-8333-${String(n).padStart(12, "0")}`;
const NOW = Date.parse("2026-12-14T00:00:00Z");
const LATER = "2026-12-14T02:00:00Z";

function image(n: number, status: "PENDING" | "VERIFIED" = "PENDING", lastRejection: AdminCollectionImage["last_rejection"] = null): AdminCollectionImage {
  return { id: imageId(n), position: n, status, format: status === "VERIFIED" ? "JPEG" : null, byte_size: null, width: null, height: null, sha256: null, verified_at: null, last_rejection: lastRejection, redaction: null, ai_ready: false };
}

function collection(count: number, status: AdminCollection["status"] = "UPLOADING", images?: AdminCollectionImage[]): AdminCollection {
  return {
    id: COLLECTION_ID,
    collection_type: "FLYER",
    store_id: STORE_ID,
    store_name: "OO마트",
    status,
    image_count: count,
    verified_count: 0,
    created_by_name: "운영자",
    created_at: "2026-12-14T00:00:00Z",
    updated_at: "2026-12-14T00:00:00Z",
    uploaded_at: null,
    cancelled_at: null,
    review_completed_at: null,
    originals_delete_after: null,
    redaction_required: false,
    ai_ready: false,
    images: images ?? Array.from({ length: count }, (_, i) => image(i + 1)),
  };
}

const cancelled = (objectsDeleted: boolean): CancelledCollection => ({ ...collection(1, "CANCELLED"), images: [image(1)], objects_deleted: objectsDeleted });

/** 업로드 시도 id. k번째 시도 */
const attempt = (n: number, k = 0) => `55555555-5555-4555-8555-${String(n * 100 + k).padStart(12, "0")}`;

const ticket = (n: number, expiresAt = LATER, token = `t${n}`, attemptId = attempt(n)): CollectionUpload => ({
  image_id: imageId(n),
  position: n,
  attempt_id: attemptId,
  uploaded: false,
  upload_url: `${ORIGIN}/storage/v1/object/upload/sign/collection-images/originals/${COLLECTION_ID}/${imageId(n)}/u?token=${token}`,
  expires_at: expiresAt,
});

const ok = <T>(data: T, status = 200): CallResult<T> => ({ ok: true, status, data });
const err = (status: number | null, type?: string, extra: Partial<ApiErrorBody["details"][number]> = {}): CallResult<never> => ({
  ok: false,
  status,
  error: status === null ? null : { code: "X", details: type ? [{ loc: ["path", "image_id"], message: "", type, ...extra }] : [] },
});

function file(name = "a.jpg", size = 1000, type = "image/jpeg") {
  return Object.assign(new Blob([new Uint8Array(size)], { type }), { name });
}

/** 기본: 모든 호출 성공. 테스트가 필요한 메서드만 덮어쓴다. */
function setup(overrides: Partial<CollectionsApi> = {}, put?: PutFile, extra: Partial<MachineDeps> = {}) {
  const api: CollectionsApi = {
    create: vi.fn(async (body) => ok({ collection: collection(body.image_count), uploads: Array.from({ length: body.image_count }, (_, i) => ticket(i + 1)) }, 201)),
    get: vi.fn(async () => ok(collection(1))),
    uploadUrl: vi.fn(async (_id, imgId) => ok(ticket(Number(imgId.slice(-2)), LATER, "fresh"))),
    verify: vi.fn(async (_id, imgId) => ok(image(Number(imgId.slice(-2)), "VERIFIED"))),
    finalize: vi.fn(async () => ok(collection(1, "UPLOADED"))),
    cancel: vi.fn(async () => ok(cancelled(true))),
    ...overrides,
  };
  const putImpl: PutFile =
    put ??
    vi.fn(async (_url, blob, _type, onProgress) => {
      onProgress(blob.size / 2, blob.size);
      onProgress(blob.size, blob.size);
      return { status: 200 };
    });
  const controller = new UploadController({ api, put: putImpl, now: () => NOW, storageOrigin: ORIGIN, newKey: () => "collection:key-1", ...extra });
  return { api, put: putImpl, controller };
}

const kinds = (controller: UploadController) => controller.getState().slots.map((slot) => slot.state.kind);

describe("UploadController 성공 흐름", () => {
  it("생성 → 장마다 PUT·verify → finalize", async () => {
    const { api, put, controller } = setup();
    const seen: number[] = [];
    controller.subscribe(() => {
      const slot = controller.getState().slots[0];
      if (slot?.state.kind === "uploading") seen.push(slot.state.loaded);
    });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file("a.jpg"), file("b.HEIC", 2000, "")] });

    const state = controller.getState();
    expect(state.phase).toBe("done");
    expect(kinds(controller)).toEqual(["verified", "verified"]);
    expect(api.create).toHaveBeenCalledWith(
      { collection_type: "FLYER", store_id: STORE_ID, image_count: 2, idempotency_key: "collection:key-1" },
      expect.any(AbortSignal),
    );
    // 본문에 파일 이름이 없다(contract 5.5.2)
    expect(JSON.stringify(vi.mocked(api.create).mock.calls)).not.toMatch(/a\.jpg|b\.HEIC/);
    // 형식이 빈 HEIC는 확장자로 Content-Type을 정한다
    expect(vi.mocked(put).mock.calls.map((call) => call[2])).toEqual(["image/jpeg", "image/heic"]);
    expect(api.verify).toHaveBeenCalledTimes(2);
    expect(api.finalize).toHaveBeenCalledTimes(1);
    expect(api.uploadUrl).not.toHaveBeenCalled();
    expect(seen).toContain(500);
  });

  it("브라우저 확인에 걸린 파일이 있으면 만들지 않는다(15MB 초과·형식)", async () => {
    const { api, controller } = setup();
    await controller.start({
      collectionType: "RECEIPT",
      storeId: STORE_ID,
      files: [file("ok.png", 10, "image/png"), file("big.jpg", 15 * 1024 * 1024 + 1), file("x.gif", 10, "image/gif")],
    });
    expect(api.create).not.toHaveBeenCalled();
    expect(controller.getState().phase).toBe("selecting");
    expect(controller.getState().slots.map((slot) => (slot.state.kind === "failed" ? slot.state.failure : slot.state.kind))).toEqual([
      "ready",
      { kind: "local", problem: "too_large" },
      { kind: "local", problem: "unsupported_type" },
    ]);
  });

  it("11장은 만들지 않는다", async () => {
    const { api, controller } = setup();
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: Array.from({ length: 11 }, (_, i) => file(`${i}.jpg`)) });
    expect(api.create).not.toHaveBeenCalled();
  });
});

describe("이미지별 실패·재시도", () => {
  it("한 장의 PUT이 네트워크 오류면 그 장만 실패, 재시도로 끝난다", async () => {
    let calls = 0;
    const put: PutFile = vi.fn(async (url): Promise<PutResult> => {
      calls += 1;
      return url.includes(imageId(2)) && calls <= 2 ? { status: null } : { status: 200 };
    });
    const { api, controller } = setup({}, put, { concurrency: 1 });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file("a.jpg"), file("b.jpg")] });
    expect(kinds(controller)).toEqual(["verified", "failed"]);
    expect(controller.getState().phase).toBe("uploading");
    expect(api.finalize).not.toHaveBeenCalled();

    await controller.retry(2);
    expect(kinds(controller)).toEqual(["verified", "verified"]);
    expect(controller.getState().phase).toBe("done");
    expect(api.verify).toHaveBeenCalledTimes(2);
  });

  it("verify가 503이면 확인만 다시 한다(PUT 다시 안 함)", async () => {
    let first = true;
    const { api, put, controller } = setup({
      verify: vi.fn(async (_id, imgId) => {
        if (first) {
          first = false;
          return err(503);
        }
        return ok(image(Number(imgId.slice(-2)), "VERIFIED"));
      }),
    });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    expect(controller.getState().slots[0]?.state).toEqual({ kind: "failed", failure: { kind: "verify_failed" } });
    await controller.retry(1);
    expect(put).toHaveBeenCalledTimes(1);
    expect(api.verify).toHaveBeenCalledTimes(2);
    expect(controller.getState().phase).toBe("done");
  });

  it("verify 거부(415)는 다른 파일을 고르게 하고, 새 URL로 다시 올린다", async () => {
    let rejected = false;
    const { api, put, controller } = setup({
      verify: vi.fn(async (_id, imgId) => {
        if (!rejected) {
          rejected = true;
          return err(415, "unsupported_format");
        }
        return ok(image(Number(imgId.slice(-2)), "VERIFIED"));
      }),
    });
    await controller.start({ collectionType: "PRICE_TAG", storeId: STORE_ID, files: [file()] });
    const slot = controller.getState().slots[0]!;
    expect(slot.state).toEqual({ kind: "failed", failure: { kind: "rejected", type: "unsupported_format" } });
    expect(slot.ticket).toBeNull();

    // 같은 바이트는 같은 결과라 '다시'는 막는다
    await controller.retry(1);
    expect(api.verify).toHaveBeenCalledTimes(1);

    await controller.replaceFile(1, file("c.png", 50, "image/png"));
    // 거부로 서버가 시도를 바꿨다 → 현재 시도를 읽고 그 시도를 replace(새로 고른 파일)
    expect(vi.mocked(api.uploadUrl).mock.calls.map((call) => call[2])).toEqual([{ replace: false }, { replace: true, attemptId: attempt(1) }]);
    expect(vi.mocked(put).mock.calls[1]?.[0]).toContain("token=fresh");
    expect(controller.getState().phase).toBe("done");
  });

  it("중복 이미지는 기존 수집 id를 보여 준다", async () => {
    const other = "44444444-4444-4444-8444-444444444444";
    const { controller } = setup({ verify: vi.fn(async () => err(409, "duplicate_image", { existingCollectionId: other })) });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    expect(controller.getState().slots[0]?.state).toEqual({ kind: "failed", failure: { kind: "rejected", type: "duplicate_image", existingCollectionId: other } });
  });

  it("Storage 413(버킷 한도)은 거부로, 출처를 모르는 PUT 409(경로에 이미 객체)는 자동 확인하지 않고 관리자가 고르게", async () => {
    const put: PutFile = vi.fn(async (url) => ({ status: url.includes(imageId(1)) ? 413 : 409 }));
    const { api, controller } = setup({}, put);
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file("a.jpg"), file("b.jpg")] });
    expect(controller.getState().slots.map((slot) => slot.state)).toEqual([
      { kind: "failed", failure: { kind: "rejected", type: "file_too_large" } },
      { kind: "on_server" },
    ]);
    expect(api.verify).not.toHaveBeenCalled();
  });

  it("verify 409 not_uploaded면 한 번 다시 올린다", async () => {
    let first = true;
    const { put, controller } = setup({
      verify: vi.fn(async () => {
        if (first) {
          first = false;
          return err(409, "not_uploaded");
        }
        return ok(image(1, "VERIFIED"));
      }),
    });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    expect(put).toHaveBeenCalledTimes(2);
    expect(controller.getState().phase).toBe("done");
  });

  it("API가 준 업로드 주소가 다른 출처면 올리지 않는다", async () => {
    const { put, controller } = setup({
      create: vi.fn(async () =>
        ok({ collection: collection(1), uploads: [{ ...ticket(1), upload_url: "https://evil.example/storage/v1/object/upload/sign/collection-images/x?token=t" }] }, 201),
      ),
    });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    expect(put).not.toHaveBeenCalled();
    expect(controller.getState().slots[0]?.state).toEqual({ kind: "failed", failure: { kind: "untrusted_url" } });
  });
});

describe("Storage 실패 분류(로컬 storage-api는 모두 HTTP 400, 원인은 본문 statusCode — contract 5.5.2)", () => {
  it.each([
    [{ status: 200 }, "uploaded"],
    [{ status: null }, "network"],
    [{ status: 400, storageCode: 400 }, "token"],
    [{ status: 400, storageCode: 415 }, "bad_type"],
    [{ status: 400, storageCode: 413 }, "too_large"],
    [{ status: 400, storageCode: 409 }, "exists"],
    [{ status: 400, storageCode: null }, "token"],
    [{ status: 413 }, "too_large"],
    [{ status: 409 }, "exists"],
    [{ status: 403 }, "token"],
    [{ status: 500 }, "failed"],
    [{ status: 400, storageCode: 500 }, "failed"],
  ] as const)("%j → %s", (result, outcome) => {
    expect(classifyPut(result)).toBe(outcome);
  });

  it("본문 statusCode 읽기(문자열·숫자, 범위 밖·깨진 JSON은 null)", () => {
    expect(storageCodeOf('{"statusCode":"415","error":"invalid_mime_type","message":"x"}')).toBe(415);
    expect(storageCodeOf('{"statusCode":409}')).toBe(409);
    expect(storageCodeOf('{"statusCode":"abc"}')).toBeNull();
    expect(storageCodeOf('{"statusCode":"200"}')).toBeNull();
    expect(storageCodeOf("<html>")).toBeNull();
    expect(storageCodeOf("")).toBeNull();
  });

  it("400 + 415(형식 거부)는 URL을 다시 받지 않고 거부로", async () => {
    const put: PutFile = vi.fn(async () => ({ status: 400, storageCode: 415 }));
    const { api, controller } = setup({}, put);
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    expect(api.uploadUrl).not.toHaveBeenCalled();
    expect(put).toHaveBeenCalledTimes(1);
    expect(controller.getState().slots[0]?.state).toEqual({ kind: "failed", failure: { kind: "rejected", type: "unsupported_format" } });
  });

  it("400 + 413(크기)는 거부, 400 + 409(이미 있음, 출처 모름)는 관리자가 고르게", async () => {
    const put: PutFile = vi.fn(async (url) => (url.includes(imageId(1)) ? { status: 400, storageCode: 413 } : { status: 400, storageCode: 409 }));
    const { api, controller } = setup({}, put);
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file("a.jpg"), file("b.jpg")] });
    expect(controller.getState().slots.map((slot) => slot.state)).toEqual([
      { kind: "failed", failure: { kind: "rejected", type: "file_too_large" } },
      { kind: "on_server" },
    ]);
    expect(api.uploadUrl).not.toHaveBeenCalled();
    expect(api.verify).not.toHaveBeenCalled();
  });

  it("400 + 400(InvalidJWT)은 URL 1회 재발급 뒤 성공", async () => {
    let n = 0;
    const put: PutFile = vi.fn(async () => ((n += 1) === 1 ? { status: 400, storageCode: 400 } : { status: 200 }));
    const { api, controller } = setup({}, put);
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    expect(api.uploadUrl).toHaveBeenCalledTimes(1);
    expect(controller.getState().phase).toBe("done");
  });
});

describe("서명 URL 만료", () => {
  it("expires_at이 지났으면 PUT 전에 URL을 다시 받는다", async () => {
    const { api, put, controller } = setup({
      create: vi.fn(async () => ok({ collection: collection(1), uploads: [ticket(1, "2026-12-13T23:59:00Z", "old")] }, 201)),
    });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    expect(api.uploadUrl).toHaveBeenCalledTimes(1);
    expect(vi.mocked(put).mock.calls[0]?.[0]).toContain("token=fresh");
    expect(controller.getState().phase).toBe("done");
  });

  it("만료 1분 전부터는 다시 받는다", async () => {
    const { api, controller } = setup({
      create: vi.fn(async () => ok({ collection: collection(1), uploads: [ticket(1, "2026-12-14T00:00:59Z", "old")] }, 201)),
    });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    expect(api.uploadUrl).toHaveBeenCalledTimes(1);
  });

  it("Storage가 토큰을 거부(400)하면 URL을 한 번만 다시 받는다", async () => {
    const put: PutFile = vi.fn(async () => ({ status: 400 }));
    const { api, controller } = setup({}, put);
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    expect(api.uploadUrl).toHaveBeenCalledTimes(1);
    expect(put).toHaveBeenCalledTimes(2);
    expect(controller.getState().slots[0]?.state).toEqual({ kind: "failed", failure: { kind: "upload_failed" } });
  });
});

describe("취소", () => {
  it("진행 중인 PUT을 끊고 cancel을 부른다", async () => {
    let signal: AbortSignal | undefined;
    const put: PutFile = vi.fn(
      (_url, _blob, _type, _progress, s) =>
        new Promise<PutResult>((_resolve, reject) => {
          signal = s;
          s.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
        }),
    );
    const { api, controller } = setup({}, put);
    const running = controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    await vi.waitFor(() => expect(controller.getState().slots[0]?.state.kind).toBe("uploading"));

    await controller.cancel();
    await running;
    expect(signal?.aborted).toBe(true);
    expect(api.cancel).toHaveBeenCalledWith(COLLECTION_ID, expect.any(AbortSignal));
    expect(controller.getState().phase).toBe("cancelled");
    expect(api.verify).not.toHaveBeenCalled();
    expect(api.finalize).not.toHaveBeenCalled();
  });

  it("취소가 실패하면 끊긴 장을 다시 할 수 있게 돌린다", async () => {
    const put: PutFile = vi.fn(
      (_url, _blob, _type, _progress, s) => new Promise<PutResult>((_resolve, reject) => s.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")))),
    );
    const { controller } = setup({ cancel: vi.fn(async () => err(503)) }, put);
    const running = controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    await vi.waitFor(() => expect(controller.getState().slots[0]?.state.kind).toBe("uploading"));
    await controller.cancel();
    await running;
    expect(controller.getState().phase).toBe("uploading");
    expect(controller.getState().notice).toEqual({ kind: "cancel_failed" });
    expect(controller.getState().slots[0]?.state).toEqual({ kind: "failed", failure: { kind: "upload_failed" } });
  });

  it("다른 곳에서 취소·완료된 수집(409 not_uploading)은 stale", async () => {
    const { controller } = setup({ verify: vi.fn(async () => err(409, "not_uploading")) });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    expect(controller.getState().phase).toBe("stale");
  });
});

describe("생성 실패·멱등 키", () => {
  it("네트워크 오류 뒤 같은 입력으로 다시 보내면 같은 키", async () => {
    let n = 0;
    const keys: string[] = [];
    const { api, controller } = setup({
      create: vi.fn(async (body) => {
        keys.push(body.idempotency_key);
        n += 1;
        return n === 1 ? err(null) : ok({ collection: collection(1), uploads: [ticket(1)] }, 200);
      }),
    }, undefined, { newKey: () => `collection:key-${keys.length}` });
    const files = [file()];
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files });
    expect(controller.getState().notice).toEqual({ kind: "create_failed", reason: "unavailable" });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files });
    expect(keys[0]).toBe(keys[1]);
    expect(api.create).toHaveBeenCalledTimes(2);
    expect(controller.getState().phase).toBe("done");
  });

  it("입력을 바꾸면 새 키", async () => {
    const keys: string[] = [];
    let i = 0;
    const { controller } = setup(
      {
        create: vi.fn(async (body) => {
          keys.push(body.idempotency_key);
          return err(503);
        }),
      },
      undefined,
      { newKey: () => `collection:key-${(i += 1)}` },
    );
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    await controller.start({ collectionType: "RECEIPT", storeId: STORE_ID, files: [file()] });
    expect(keys).toEqual(["collection:key-1", "collection:key-2"]);
  });

  it("마트 비활성(422 inactive)은 안내", async () => {
    const { controller } = setup({ create: vi.fn(async () => ({ ok: false as const, status: 422, error: { code: "VALIDATION_ERROR", details: [{ loc: ["body", "store_id"], message: "", type: "inactive" }] } })) });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    expect(controller.getState().notice).toEqual({ kind: "create_failed", reason: "store_inactive" });
    expect(controller.getState().phase).toBe("selecting");
  });

  it("같은 키 재요청(200)에 이미 VERIFIED인 장은 올리지 않고 서버 사진으로, 관리자가 완료", async () => {
    const { put, controller } = setup({
      create: vi.fn(async () => ok({ collection: collection(2, "UPLOADING", [image(1, "VERIFIED"), image(2)]), uploads: [ticket(2)] }, 200)),
    });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file("a.jpg"), file("b.jpg")] });
    expect(put).toHaveBeenCalledTimes(1);
    // 1번은 이 화면이 확인하지 않은 VERIFIED → 서버 사진으로, 자동 완료 없음 → 관리자가 '완료하기'
    expect(controller.getState().slots.map((slot) => [slot.state.kind, slot.own, slot.file === null])).toEqual([
      ["verified", false, true],
      ["verified", true, false],
    ]);
    expect(controller.getState().phase).toBe("uploading");
    await controller.finalize();
    expect(controller.getState().phase).toBe("done");
  });
});

describe("이어 올리기(상세 화면)", () => {
  it("PENDING 장은 파일을 고르게 하고, 마지막 장이 확인되면 finalize", async () => {
    const existing = collection(2, "UPLOADING", [image(1, "VERIFIED"), image(2, "PENDING", "undecodable")]);
    const api: CollectionsApi = {
      create: vi.fn(),
      get: vi.fn(),
      uploadUrl: vi.fn(async () => ok(ticket(2))),
      verify: vi.fn(async () => ok(image(2, "VERIFIED"))),
      finalize: vi.fn(async () => ok(collection(2, "UPLOADED"))),
      cancel: vi.fn(),
    };
    const put: PutFile = vi.fn(async () => ({ status: 200 }));
    const controller = UploadController.forExisting({ api, put, now: () => NOW, storageOrigin: ORIGIN }, existing);
    expect(controller.getState().slots[1]?.state).toEqual({ kind: "failed", failure: { kind: "rejected", type: "undecodable" } });
    await controller.resume();
    expect(api.uploadUrl).not.toHaveBeenCalled();
    await controller.replaceFile(2, file("new.webp", 10, "image/webp"));
    expect(vi.mocked(put).mock.calls[0]?.[2]).toBe("image/webp");
    // 새로 고른 파일은 replace=true로 URL을 받는다(서버가 옛 원본을 지우고 새 경로)
    expect(api.uploadUrl).toHaveBeenCalledWith(COLLECTION_ID, imageId(2), { replace: true, attemptId: attempt(2) }, expect.any(AbortSignal));
    // 1번은 이 화면이 확인하지 않은 장 → 자동 완료 없음
    expect(api.finalize).not.toHaveBeenCalled();
    await controller.finalize();
    expect(controller.getState().phase).toBe("done");
  });

  it("finalize 409 images_not_verified면 그 장을 다시 하게 한다", async () => {
    const existing = collection(1, "UPLOADING", [image(1, "PENDING")]);
    const api: CollectionsApi = {
      create: vi.fn(),
      get: vi.fn(),
      uploadUrl: vi.fn(async () => ok(ticket(1))),
      verify: vi.fn(async () => ok(image(1, "VERIFIED"))),
      finalize: vi.fn(async () => ({ ok: false as const, status: 409, error: { code: "CONFLICT", details: [{ loc: ["path", "id"], message: "", type: "images_not_verified", imageIds: [imageId(1)] }] } })),
      cancel: vi.fn(),
    };
    const controller = UploadController.forExisting({ api, put: vi.fn(async () => ({ status: 200 })), now: () => NOW, storageOrigin: ORIGIN }, existing);
    await controller.resume();
    expect(controller.getState().slots[0]?.state).toEqual({ kind: "needs_file" });
    await controller.replaceFile(1, file());
    expect(controller.getState().phase).toBe("uploading");
    expect(controller.getState().notice).toEqual({ kind: "finalize_failed" });
    expect(controller.getState().slots[0]?.state).toEqual({ kind: "failed", failure: { kind: "upload_failed" } });
  });
});

const uploadedTicket = (n: number, attemptId = attempt(n)): CollectionUpload => ({ image_id: imageId(n), position: n, attempt_id: attemptId, uploaded: true, upload_url: null, expires_at: null });
const deps = (api: Partial<CollectionsApi>, put: PutFile = vi.fn(async () => ({ status: 200 })), extra: Partial<MachineDeps> = {}): MachineDeps => ({
  api: {
    create: vi.fn(),
    get: vi.fn(),
    uploadUrl: vi.fn(async (_id, imgId) => ok(ticket(Number(imgId.slice(-2)), LATER, "fresh"))),
    verify: vi.fn(async (_id, imgId) => ok(image(Number(imgId.slice(-2)), "VERIFIED"))),
    finalize: vi.fn(async () => ok(collection(1, "UPLOADED"))),
    cancel: vi.fn(async () => ok(cancelled(true))),
    ...api,
  },
  put,
  now: () => NOW,
  storageOrigin: ORIGIN,
  sleep: async () => {},
  ...extra,
});

describe("이어 올리기 세 경계(리뷰 S1-3)", () => {
  it("PUT 성공·verify 전 이탈: 서버 원본이 있으면 다시 올리지 않고, 관리자가 고르면 그 원본으로 확인 → 확정", async () => {
    const d = deps({ uploadUrl: vi.fn(async () => ok(uploadedTicket(1))) });
    const controller = UploadController.forExisting(d, collection(1));
    expect(kinds(controller)).toEqual(["checking"]);
    await controller.resume();
    expect(d.api.uploadUrl).toHaveBeenCalledWith(COLLECTION_ID, imageId(1), { replace: false }, expect.any(AbortSignal));
    expect(kinds(controller)).toEqual(["on_server"]);
    expect(d.api.verify).not.toHaveBeenCalled();

    await controller.confirmServerCopy(1);
    expect(d.put).not.toHaveBeenCalled();
    expect(d.api.verify).toHaveBeenCalledTimes(1);
    expect(controller.getState().slots[0]).toMatchObject({ serverCopy: true, own: false, state: { kind: "verified" } });
    // 이 화면이 올린 사진이 아니라 관리자가 고른 서버 사진 → 자동 완료 없이 '완료하기'
    expect(d.api.finalize).not.toHaveBeenCalled();
    await controller.finalize();
    expect(controller.getState().phase).toBe("done");
  });

  it("PUT 성공·verify 전 이탈: 다른 사진을 고르면 replace=true로 새 경로에 올려 서버가 확인하는 파일 = 고른 파일", async () => {
    const issued: ({ replace: false } | { replace: true; attemptId: string })[] = [];
    const d = deps({
      uploadUrl: vi.fn(async (_id, _img, options) => {
        issued.push(options);
        return ok(options.replace ? ticket(1, LATER, "replaced", attempt(1, 1)) : uploadedTicket(1));
      }),
    });
    const controller = UploadController.forExisting(d, collection(1));
    await controller.resume();
    const picked = file("new.png", 77, "image/png");
    await controller.replaceFile(1, picked);
    // 알아본 시도(attempt(1))를 replace → 새 시도(attempt(1, 1))로 올리고 그 시도로 verify
    expect(issued).toEqual([{ replace: false }, { replace: true, attemptId: attempt(1) }]);
    expect(vi.mocked(d.api.verify).mock.calls.map((call) => call[2])).toEqual([attempt(1, 1)]);
    const [url, sent] = vi.mocked(d.put).mock.calls[0]!;
    expect(url).toContain("token=replaced");
    expect(sent).toBe(picked);
    expect(controller.getState().slots[0]).toMatchObject({ serverCopy: false, replace: false, state: { kind: "verified" } });
    expect(controller.getState().phase).toBe("done");
  });

  it("화면을 연 뒤 서버에서 VERIFIED가 됨(upload-url 409 already_verified): 확인된 장으로 보이되 자동 완료하지 않고 관리자가 완료", async () => {
    const d = deps({ uploadUrl: vi.fn(async () => err(409, "already_verified")) });
    const controller = UploadController.forExisting(d, collection(1));
    await controller.resume();
    expect(controller.getState().slots[0]).toMatchObject({ own: false, state: { kind: "verified" } });
    expect(d.api.verify).not.toHaveBeenCalled();
    expect(d.api.finalize).not.toHaveBeenCalled();
    await controller.finalize();
    expect(controller.getState().phase).toBe("done");
  });

  it("다른 화면이 이미 확인한 장에 새 파일을 고르면(replace 409 already_verified) 올리지 않고, 서버 사진으로 보이며 자동 완료하지 않는다", async () => {
    const d = deps({
      uploadUrl: vi.fn(async (_id, _img, options) => (options.replace ? err(409, "already_verified") : ok(uploadedTicket(1)))),
    });
    const controller = UploadController.forExisting(d, collection(1));
    await controller.resume();
    await controller.replaceFile(1, file("mine.jpg"));
    expect(d.put).not.toHaveBeenCalled();
    expect(controller.getState().slots[0]).toMatchObject({ file: null, own: false, state: { kind: "verified" } });
    expect(d.api.finalize).not.toHaveBeenCalled();
  });

  it("verify 응답 소실(새로 고침 뒤 모두 VERIFIED): 상세를 열면 서버 사진을 보고 '완료하기'(자동 완료 없음)", async () => {
    const d = deps({});
    const controller = UploadController.forExisting(d, collection(2, "UPLOADING", [image(1, "VERIFIED"), image(2, "VERIFIED")]));
    await controller.resume();
    expect(d.api.uploadUrl).not.toHaveBeenCalled();
    expect(d.api.finalize).not.toHaveBeenCalled();
    expect(controller.getState().phase).toBe("uploading");
    await controller.finalize();
    expect(controller.getState().phase).toBe("done");
  });

  it("객체 없음: 새 URL을 받아 두고 사진을 고르게 한다 → 고른 파일을 replace=true로 올림", async () => {
    const d = deps({ uploadUrl: vi.fn(async (_id, _img, options) => ok(ticket(1, LATER, options.replace ? "replaced" : "probe"))) });
    const controller = UploadController.forExisting(d, collection(1));
    await controller.resume();
    expect(kinds(controller)).toEqual(["needs_file"]);
    await controller.replaceFile(1, file());
    expect(vi.mocked(d.put).mock.calls[0]?.[0]).toContain("token=replaced");
    expect(controller.getState().phase).toBe("done");
  });

  it("서버 원본으로 확인하려는데 그사이 객체가 사라짐(verify 409 not_uploaded) → 사진을 고르게", async () => {
    let probes = 0;
    const d = deps({
      uploadUrl: vi.fn(async () => ((probes += 1) === 1 ? ok(uploadedTicket(1)) : ok(ticket(1)))),
      verify: vi.fn(async () => err(409, "not_uploaded")),
    });
    const controller = UploadController.forExisting(d, collection(1));
    await controller.resume();
    await controller.confirmServerCopy(1);
    expect(d.put).not.toHaveBeenCalled();
    expect(kinds(controller)).toEqual(["needs_file"]);
  });

  it("서버 상태를 못 읽으면(503) 그 장만 '다시 알아보기'", async () => {
    let n = 0;
    const d = deps({ uploadUrl: vi.fn(async () => ((n += 1) === 1 ? err(503) : ok(uploadedTicket(1)))) });
    const controller = UploadController.forExisting(d, collection(1));
    await controller.resume();
    expect(controller.getState().slots[0]?.state).toEqual({ kind: "failed", failure: { kind: "check_failed" } });
    await controller.retry(1);
    expect(kinds(controller)).toEqual(["on_server"]);
  });

  it("같은 키 생성 재요청에서 uploaded=true인 장은 이 화면이 올린 게 아니라 자동 확인하지 않고 관리자가 고르게(codex 재리뷰 2)", async () => {
    let n = 0;
    const { api, put, controller } = setup({
      create: vi.fn(async () => ((n += 1) === 1 ? err(null) : ok({ collection: collection(2), uploads: [uploadedTicket(1), ticket(2)] }, 200))),
    });
    const files = [file("a.jpg"), file("b.jpg")];
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files });
    expect(vi.mocked(api.create).mock.calls.map((call) => call[0].idempotency_key)).toEqual(["collection:key-1", "collection:key-1"]);
    expect(vi.mocked(put).mock.calls.map((call) => call[1])).toEqual([files[1]]);
    expect(api.verify).toHaveBeenCalledTimes(1);
    expect(kinds(controller)).toEqual(["on_server", "verified"]);
    expect(controller.getState().slots[0]?.file).toBeNull();
    expect(api.finalize).not.toHaveBeenCalled();
  });

  it("크기·형식이 같아도 다른 파일 객체면 새 키(서버의 옛 원본을 이 파일로 오인하지 않는다)", async () => {
    const keys: string[] = [];
    let i = 0;
    const { controller } = setup({ create: vi.fn(async (body) => (keys.push(body.idempotency_key), err(503))) }, undefined, { newKey: () => `collection:key-${(i += 1)}` });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file("a.jpg")] });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file("a.jpg")] });
    expect(keys).toEqual(["collection:key-1", "collection:key-2"]);
  });

  it("verify 409 attempt_mismatch(검증 전·도중 다른 화면이 교체): 현재 시도를 다시 읽어 확인하지 않고 멈춘다", async () => {
    const { api, controller } = setup({ verify: vi.fn(async () => err(409, "attempt_mismatch")) });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    expect(api.verify).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api.verify).mock.calls[0]?.[2]).toBe(attempt(1));
    expect(api.uploadUrl).not.toHaveBeenCalled();
    expect(api.finalize).not.toHaveBeenCalled();
    expect(controller.getState().slots[0]?.state).toEqual({ kind: "failed", failure: { kind: "conflict" } });
    // '다시'로는 못 하고 사진을 다시 골라야 한다
    await controller.retry(1);
    expect(api.verify).toHaveBeenCalledTimes(1);
  });

  it("이 화면의 PUT 응답이 사라진 뒤 PUT 409: 성공을 모르므로 자동 확인하지 않고 관리자가 고르게", async () => {
    let n = 0;
    const put: PutFile = vi.fn(async () => ((n += 1) === 1 ? { status: null } : { status: 400, storageCode: 409 }));
    const { api, controller } = setup({}, put);
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    expect(controller.getState().slots[0]?.state).toEqual({ kind: "failed", failure: { kind: "upload_failed" } });
    await controller.retry(1);
    expect(api.verify).not.toHaveBeenCalled();
    expect(kinds(controller)).toEqual(["on_server"]);
    await controller.confirmServerCopy(1);
    expect(api.verify).toHaveBeenCalledTimes(1);
    expect(api.finalize).not.toHaveBeenCalled();
  });

  it("URL을 다시 받았더니 다른 시도면(다른 화면이 교체) 이 파일을 올리지 않고 멈춘다", async () => {
    const { api, put, controller } = setup({
      create: vi.fn(async () => ok({ collection: collection(1), uploads: [ticket(1, "2026-12-13T23:00:00Z")] }, 201)),
      uploadUrl: vi.fn(async () => ok(ticket(1, LATER, "other", attempt(1, 7)))),
    });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    expect(put).not.toHaveBeenCalled();
    expect(api.verify).not.toHaveBeenCalled();
    expect(controller.getState().slots[0]?.state).toEqual({ kind: "failed", failure: { kind: "conflict" } });
  });

  it("동시 replace에서 짐(409 attempt_mismatch): URL 없이 멈추고, 다시 고르면 현재 시도를 읽어 그 시도를 바꾼다", async () => {
    const calls: unknown[] = [];
    let replaceTries = 0;
    const d = deps({
      uploadUrl: vi.fn(async (_id, _img, options) => {
        calls.push(options);
        if (!options.replace) return ok(uploadedTicket(1, calls.length === 1 ? attempt(1) : attempt(1, 5)));
        replaceTries += 1;
        return replaceTries === 1 ? err(409, "attempt_mismatch") : ok(ticket(1, LATER, "mine", attempt(1, 6)));
      }),
    });
    const controller = UploadController.forExisting(d, collection(1));
    await controller.resume();
    await controller.replaceFile(1, file("a.jpg"));
    expect(d.put).not.toHaveBeenCalled();
    expect(controller.getState().slots[0]?.state).toEqual({ kind: "failed", failure: { kind: "conflict" } });

    const chosen = file("b.png", 30, "image/png");
    await controller.replaceFile(1, chosen);
    expect(calls).toEqual([{ replace: false }, { replace: true, attemptId: attempt(1) }, { replace: false }, { replace: true, attemptId: attempt(1, 5) }]);
    expect(vi.mocked(d.put).mock.calls.map((call) => call[1])).toEqual([chosen]);
    expect(vi.mocked(d.api.verify).mock.calls.map((call) => call[2])).toEqual([attempt(1, 6)]);
    expect(controller.getState().phase).toBe("done");
  });

  it("서버 원본으로 확인을 누른 사이 다른 화면이 교체했으면(verify attempt_mismatch) 멈춘다", async () => {
    const d = deps({ uploadUrl: vi.fn(async () => ok(uploadedTicket(1))), verify: vi.fn(async () => err(409, "attempt_mismatch")) });
    const controller = UploadController.forExisting(d, collection(1));
    await controller.resume();
    await controller.confirmServerCopy(1);
    expect(vi.mocked(d.api.verify).mock.calls[0]?.[2]).toBe(attempt(1));
    expect(controller.getState().slots[0]?.state).toEqual({ kind: "failed", failure: { kind: "conflict" } });
    expect(d.api.finalize).not.toHaveBeenCalled();
  });

  it("verify 503 VERIFY_BUSY는 기다렸다 다시(최대 2번), 그래도 바쁘면 '다시 확인'", async () => {
    const busy: CallResult<never> = { ok: false, status: 503, error: { code: "VERIFY_BUSY", details: [] } };
    const sleep = vi.fn(async () => {});
    let n = 0;
    const { api, controller } = setup({ verify: vi.fn(async () => ((n += 1) <= 2 ? busy : ok(image(1, "VERIFIED")))) }, undefined, { sleep });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    expect(api.verify).toHaveBeenCalledTimes(3);
    expect(sleep).toHaveBeenCalledTimes(2);
    expect(sleep).toHaveBeenCalledWith(5000, expect.any(AbortSignal));
    expect(controller.getState().phase).toBe("done");

    const again = setup({ verify: vi.fn(async () => busy) }, undefined, { sleep: async () => {} });
    await again.controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    expect(again.api.verify).toHaveBeenCalledTimes(3);
    expect(again.controller.getState().slots[0]?.state).toEqual({ kind: "failed", failure: { kind: "verify_failed" } });
  });
});

/** PUT을 손으로 끝내는 가짜. 동시에 몇 개가 진행 중인지 센다. */
function manualPut() {
  const pending: { url: string; resolve: (result: PutResult) => void; signal: AbortSignal }[] = [];
  let running = 0;
  let peak = 0;
  const perSlot = new Map<string, number>();
  let slotPeak = 0;
  const put: PutFile = vi.fn(
    (url, _blob, _type, _progress, signal) =>
      new Promise<PutResult>((resolve, reject) => {
        const slot = url.split("/")[11]!;
        running += 1;
        peak = Math.max(peak, running);
        perSlot.set(slot, (perSlot.get(slot) ?? 0) + 1);
        slotPeak = Math.max(slotPeak, perSlot.get(slot)!);
        const done = () => {
          running -= 1;
          perSlot.set(slot, perSlot.get(slot)! - 1);
        };
        pending.push({ url, signal, resolve: (result) => (done(), resolve(result)) });
        signal.addEventListener("abort", () => (done(), reject(new DOMException("aborted", "AbortError"))));
      }),
  );
  return { put, pending, stats: () => ({ running, peak, slotPeak }) };
}

describe("자동 확인·완료는 이 화면이 PUT을 성공시킨 장만(codex 재리뷰 2, claude-main 원칙)", () => {
  /** 생성 응답이 유실된 뒤, 다른 화면 B가 같은 수집 2번 장을 교체해 PUT(시도 attempt(2, 9))했다 */
  function afterCreateLost(second: "pending" | "verified") {
    let n = 0;
    return setup({
      create: vi.fn(async () => {
        n += 1;
        if (n === 1) return err(null);
        const images = [image(1), second === "verified" ? image(2, "VERIFIED") : image(2)];
        const uploads = second === "verified" ? [ticket(1)] : [ticket(1), uploadedTicket(2, attempt(2, 9))];
        return ok({ collection: collection(2, "UPLOADING", images), uploads }, 200);
      }),
    });
  }

  it("B가 교체 PUT 뒤 검증 전에 멈춤 → A의 같은 키 재시도: 2번은 자동 verify 0, 자동 finalize 0, 관리자가 고른다", async () => {
    const { api, put, controller } = afterCreateLost("pending");
    const files = [file("a1.jpg"), file("a2.jpg")];
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files });
    expect(vi.mocked(put).mock.calls.map((call) => call[1])).toEqual([files[0]]);
    expect(vi.mocked(api.verify).mock.calls.map((call) => call[1])).toEqual([imageId(1)]);
    expect(kinds(controller)).toEqual(["verified", "on_server"]);
    expect(controller.getState().slots[1]).toMatchObject({ file: null, attemptId: attempt(2, 9) });
    expect(api.finalize).not.toHaveBeenCalled();

    // 관리자가 '올라간 사진으로 확인'을 골라야 그 시도로 verify. 그래도 자동 완료는 없다
    await controller.confirmServerCopy(2);
    expect(vi.mocked(api.verify).mock.calls[1]?.slice(1, 3)).toEqual([imageId(2), attempt(2, 9)]);
    expect(api.finalize).not.toHaveBeenCalled();
    await controller.finalize();
    expect(controller.getState().phase).toBe("done");
  });

  it("B가 교체 PUT·검증 직후 멈춤 → A의 같은 키 재시도: 2번은 VERIFIED로 오지만 서버 사진으로만 보이고 자동 finalize 0", async () => {
    const { api, put, controller } = afterCreateLost("verified");
    const files = [file("a1.jpg"), file("a2.jpg")];
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files });
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files });
    expect(vi.mocked(put).mock.calls.map((call) => call[1])).toEqual([files[0]]);
    expect(controller.getState().slots[1]).toMatchObject({ file: null, own: false, state: { kind: "verified" } });
    expect(api.finalize).not.toHaveBeenCalled();
    expect(controller.getState().phase).toBe("uploading");
  });

  it("정상 새 수집(모든 장을 이 화면이 PUT·verify)은 여전히 자동 완료", async () => {
    const { api, controller } = setup();
    await controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file("a.jpg"), file("b.jpg"), file("c.jpg")] });
    expect(controller.getState().slots.every((slot) => slot.own)).toBe(true);
    expect(api.finalize).toHaveBeenCalledTimes(1);
    expect(controller.getState().phase).toBe("done");
  });

  it("이어 올리기에서 이 화면이 새로 고른 파일만으로 남은 장을 끝내면 자동 완료", async () => {
    const d = deps({ uploadUrl: vi.fn(async (_id, imgId, options) => ok(ticket(Number(imgId.slice(-2)), LATER, "x", options.replace ? attempt(Number(imgId.slice(-2)), 1) : attempt(Number(imgId.slice(-2)))))) });
    const controller = UploadController.forExisting(d, collection(1));
    await controller.resume();
    await controller.replaceFile(1, file());
    expect(d.api.finalize).toHaveBeenCalledTimes(1);
    expect(controller.getState().phase).toBe("done");
  });
});

describe("동시 처리 상한(리뷰 S2-4): 컨트롤러 전체 한 대기열", () => {
  it("이어 올리기에서 3장 이상을 하나씩 골라도 동시에 2장까지, 한 장은 한 번에 하나", async () => {
    const manual = manualPut();
    const d = deps({ uploadUrl: vi.fn(async (_id, imgId, options) => ok(ticket(Number(imgId.slice(-2)), LATER, options.replace ? "r" : "p"))) }, manual.put);
    const controller = UploadController.forExisting(d, collection(4));
    await controller.resume();
    const runs = [1, 2, 3, 4].map((n) => controller.replaceFile(n, file(`${n}.jpg`)));
    // 같은 장을 진행 중에 다시 골라도 겹치지 않는다
    void controller.replaceFile(1, file("again.jpg"));
    await vi.waitFor(() => expect(manual.pending).toHaveLength(2));
    expect(manual.stats().running).toBe(2);
    expect(kinds(controller).filter((kind) => kind === "ready")).toHaveLength(2);

    while (manual.pending.length < 4 || manual.stats().running > 0) {
      await vi.waitFor(() => expect(manual.stats().running).toBeGreaterThan(0));
      for (const entry of manual.pending.splice(0)) entry.resolve({ status: 200 });
      await new Promise((resolve) => setTimeout(resolve, 0));
      if (controller.getState().phase === "done") break;
    }
    await Promise.all(runs);
    expect(manual.stats().peak).toBe(2);
    expect(manual.stats().slotPeak).toBe(1);
    expect(manual.put).toHaveBeenCalledTimes(4);
    expect(controller.getState().phase).toBe("done");
  });

  it("취소 실패 뒤 다시 하면 새 신호로, 동시 2장까지, 끊긴 앞 작업의 결과는 버린다", async () => {
    const manual = manualPut();
    const { controller } = setup({ cancel: vi.fn(async () => err(503)) }, manual.put);
    const running = controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file("a.jpg"), file("b.jpg"), file("c.jpg")] });
    await vi.waitFor(() => expect(manual.pending).toHaveLength(2));
    const old = manual.pending.splice(0);
    await controller.cancel();
    await running;
    expect(old.every((entry) => entry.signal.aborted)).toBe(true);
    expect(controller.getState().notice).toEqual({ kind: "cancel_failed" });
    // 차례를 기다리던 3번도 버튼(다시 올리기)이 있는 실패로
    expect(controller.getState().slots.map((slot) => slot.state)).toEqual([
      { kind: "failed", failure: { kind: "upload_failed" } },
      { kind: "failed", failure: { kind: "upload_failed" } },
      { kind: "failed", failure: { kind: "upload_failed" } },
    ]);

    // 화면에 있는 동작(장별 '다시 올리기')만으로 끝낸다
    const retries = [controller.retry(1), controller.retry(2), controller.retry(3)];
    await vi.waitFor(() => expect(manual.pending).toHaveLength(2));
    expect(manual.stats().running).toBe(2);
    expect(manual.pending.every((entry) => !entry.signal.aborted)).toBe(true);
    for (;;) {
      for (const entry of manual.pending.splice(0)) entry.resolve({ status: 200 });
      await new Promise((resolve) => setTimeout(resolve, 0));
      if (controller.getState().phase === "done") break;
    }
    await Promise.all(retries);
    expect(manual.stats().peak).toBe(2);
    expect(manual.stats().slotPeak).toBe(1);
  });

  it("끊긴 작업의 늦은 응답은 화면 상태를 바꾸지 않는다", async () => {
    let resolveVerify: ((value: CallResult<AdminCollectionImage>) => void) | undefined;
    const { controller } = setup({
      verify: vi.fn(() => new Promise<CallResult<AdminCollectionImage>>((resolve) => (resolveVerify = resolve))),
      cancel: vi.fn(async () => err(503)),
    });
    const running = controller.start({ collectionType: "FLYER", storeId: STORE_ID, files: [file()] });
    await vi.waitFor(() => expect(kinds(controller)).toEqual(["verifying"]));
    await controller.cancel();
    expect(controller.getState().slots[0]?.state).toEqual({ kind: "failed", failure: { kind: "verify_failed" } });
    resolveVerify?.(ok(image(1, "VERIFIED")));
    await running;
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(controller.getState().slots[0]?.state).toEqual({ kind: "failed", failure: { kind: "verify_failed" } });
    expect(controller.getState().phase).toBe("uploading");
  });
});

describe("취소 결과 표시(리뷰 S2-5)", () => {
  it("삭제까지 됐으면 objectsDeleted=true", async () => {
    const d = deps({ uploadUrl: vi.fn(async () => ok(uploadedTicket(1))) });
    const controller = UploadController.forExisting(d, collection(1));
    await controller.resume();
    await controller.cancel();
    expect(controller.getState()).toMatchObject({ phase: "cancelled", objectsDeleted: true });
  });

  it("취소는 됐지만 삭제 실패(objects_deleted=false)면 그대로 알린다", async () => {
    const d = deps({
      uploadUrl: vi.fn(async () => ok(uploadedTicket(1))),
      cancel: vi.fn(async () => ok(cancelled(false))),
    });
    const controller = UploadController.forExisting(d, collection(1));
    await controller.resume();
    await controller.cancel();
    expect(controller.getState()).toMatchObject({ phase: "cancelled", objectsDeleted: false });
  });
});

describe("overallProgress", () => {
  it("확인 끝난 장과 올리는 중인 장을 합친다", () => {
    const base = { imageId: null, file: null, contentType: null, ticket: null, uploaded: false, replace: false, serverCopy: false, attemptId: null, putAttemptId: null, own: false };
    expect(
      overallProgress([
        { ...base, position: 1, state: { kind: "verified" } },
        { ...base, position: 2, state: { kind: "uploading", loaded: 50, total: 100 } },
      ]),
    ).toBe(73);
    expect(overallProgress([])).toBe(0);
  });
});
