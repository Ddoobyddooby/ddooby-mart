import type { Schema } from "@ddooby-mart/api-client";
import { describe, expect, expectTypeOf, it } from "vitest";

import {
  MAX_FILE_BYTES,
  checkFile,
  checkSelection,
  contentHref,
  isTrustedUploadUrl,
  parseCollection,
  parseCollectionPage,
  parseCancelled,
  parseCreated,
  parseUpload,
  resolveContentType,
  storageOriginOf,
  ticketExpired,
} from "./collections";

const ORIGIN = "http://127.0.0.1:54321";
const ID = "11111111-1111-4111-8111-111111111111";

describe("checkFile — 브라우저 쪽 확인(안내용) 경계", () => {
  it.each([
    [1, true],
    [MAX_FILE_BYTES, true],
    [MAX_FILE_BYTES + 1, false],
  ])("%d바이트 → %s", (size, ok) => {
    expect(checkFile({ name: "a.jpg", size, type: "image/jpeg" }).ok).toBe(ok);
  });

  it("빈 파일", () => {
    expect(checkFile({ name: "a.jpg", size: 0, type: "image/jpeg" })).toEqual({ ok: false, problem: "empty" });
  });

  it.each([
    ["image/jpeg", "x", "image/jpeg"],
    ["image/png", "x", "image/png"],
    ["image/webp", "x", "image/webp"],
    ["image/heic", "x", "image/heic"],
    ["image/heif", "x", "image/heif"],
    ["IMAGE/JPEG", "x", "image/jpeg"],
    ["", "IMG_0001.HEIC", "image/heic"],
    ["", "photo.jpeg", "image/jpeg"],
    ["application/octet-stream", "p.heif", "image/heif"],
  ])("형식 %s · 이름 %s → %s", (type, name, expected) => {
    expect(resolveContentType({ name, type })).toEqual({ ok: true, contentType: expected });
  });

  it.each([
    ["image/gif", "a.gif", "unsupported_type"],
    ["image/avif", "a.avif", "unsupported_type"],
    ["image/heic-sequence", "a.heic", "unsupported_type"],
    ["application/pdf", "a.jpg", "unsupported_type"],
    ["", "noext", "unknown_type"],
    ["", "a.gif", "unknown_type"],
    ["application/octet-stream", "a.bin", "unsupported_type"],
  ])("형식 %s · 이름 %s → %s", (type, name, problem) => {
    expect(resolveContentType({ name, type })).toEqual({ ok: false, problem });
  });
});

describe("checkSelection — 장수 경계", () => {
  it.each([
    [0, { ok: false, problem: "none" }],
    [1, { ok: true }],
    [10, { ok: true }],
    [11, { ok: false, problem: "too_many" }],
  ])("%d장", (count, expected) => {
    expect(checkSelection(count)).toEqual(expected);
  });
});

describe("isTrustedUploadUrl", () => {
  const good = `${ORIGIN}/storage/v1/object/upload/sign/collection-images/originals/a/b/c?token=x`;
  it("Storage 출처의 업로드 서명 경로만", () => {
    expect(isTrustedUploadUrl(good, ORIGIN)).toBe(true);
    expect(isTrustedUploadUrl(good, null)).toBe(false);
    expect(isTrustedUploadUrl(good.replace("127.0.0.1", "localhost"), ORIGIN)).toBe(false);
    expect(isTrustedUploadUrl(good.replace("http:", "https:"), ORIGIN)).toBe(false);
    expect(isTrustedUploadUrl(`${ORIGIN}/storage/v1/object/upload/sign/other-bucket/x?token=x`, ORIGIN)).toBe(false);
    expect(isTrustedUploadUrl(`${ORIGIN}/storage/v1/object/collection-images/x`, ORIGIN)).toBe(false);
    expect(isTrustedUploadUrl(good.replace("http://", "http://u:p@"), ORIGIN)).toBe(false);
    expect(isTrustedUploadUrl("not a url", ORIGIN)).toBe(false);
  });

  it("storageOriginOf", () => {
    expect(storageOriginOf("http://127.0.0.1:54321/")).toBe(ORIGIN);
    expect(storageOriginOf("https://abc.supabase.co/path")).toBe("https://abc.supabase.co");
    expect(storageOriginOf("javascript:alert(1)")).toBeNull();
    expect(storageOriginOf(undefined)).toBeNull();
  });
});

describe("ticketExpired", () => {
  const now = Date.parse("2026-12-14T00:00:00Z");
  it("1분 여유", () => {
    expect(ticketExpired("2026-12-14T00:01:01Z", now)).toBe(false);
    expect(ticketExpired("2026-12-14T00:01:00Z", now)).toBe(true);
    expect(ticketExpired("broken", now)).toBe(true);
  });
});

describe("응답 파싱", () => {
  const collection = {
    id: ID,
    collection_type: "FLYER",
    store_id: ID,
    store_name: "OO마트",
    status: "UPLOADING",
    image_count: 2,
    verified_count: 0,
    created_by_name: "운영자",
    created_at: "2026-12-14T00:00:00Z",
    updated_at: "2026-12-14T00:00:00Z",
    uploaded_at: null,
    cancelled_at: null,
    review_completed_at: null,
    originals_delete_after: null,
  };
  const image = (position: number) => ({
    id: `33333333-3333-4333-8333-00000000000${position}`,
    position,
    status: "PENDING",
    format: null,
    byte_size: null,
    width: null,
    height: null,
    sha256: null,
    verified_at: null,
    last_rejection: null,
    redaction: null,
    ai_ready: false,
  });

  it("이미지를 순서대로 정렬", () => {
    const parsed = parseCollection({ ...collection, images: [image(2), image(1)] });
    expect(parsed?.images?.map((entry) => entry.position)).toEqual([1, 2]);
  });

  it("모르는 상태·유형은 거부", () => {
    expect(parseCollection({ ...collection, status: "DONE" })).toBeNull();
    // AI 추출 상태(T13)는 아는 상태다
    for (const status of ["PROCESSING", "PENDING_REVIEW", "FAILED", "REJECTED", "COMPLETED"]) expect(parseCollection({ ...collection, status })).not.toBeNull();
    expect(parseCollection({ ...collection, collection_type: "MANUAL" })).toBeNull();
    expect(parseCollection({ ...collection, images: [{ ...image(1), status: "DONE" }] })).toBeNull();
  });

  it("생성 응답은 images가 있어야 한다", () => {
    const upload = { image_id: image(1).id, position: 1, attempt_id: ID, uploaded: false, upload_url: "https://x", expires_at: "2026-12-14T02:00:00Z" };
    expect(parseCreated({ collection: { ...collection, images: [image(1)] }, uploads: [upload] })).not.toBeNull();
    expect(parseCreated({ collection, uploads: [upload] })).toBeNull();
  });

  it("취소 응답은 objects_deleted(boolean)와 images가 있어야 한다", () => {
    const cancelled = { ...collection, status: "CANCELLED", images: [image(1)] };
    expect(parseCancelled({ ...cancelled, objects_deleted: false })?.objects_deleted).toBe(false);
    expect(parseCancelled(cancelled)).toBeNull();
    expect(parseCancelled({ ...collection, status: "CANCELLED", objects_deleted: true })).toBeNull();
  });

  it("업로드 대상: uploaded=true면 URL·만료가 null(확인만), false면 둘 다 있어야 한다", () => {
    const base = { image_id: image(1).id, position: 1, attempt_id: ID };
    expect(parseUpload({ ...base, uploaded: true, upload_url: null, expires_at: null })).toEqual({ ...base, uploaded: true, upload_url: null, expires_at: null });
    expect(parseUpload({ ...base, uploaded: false, upload_url: "https://x", expires_at: "2026-12-14T02:00:00Z" })).not.toBeNull();
    expect(parseUpload({ ...base, uploaded: false, upload_url: null, expires_at: null })).toBeNull();
    expect(parseUpload({ ...base, uploaded: true, upload_url: "https://x", expires_at: "2026-12-14T02:00:00Z" })).toBeNull();
    expect(parseUpload({ ...base, upload_url: "https://x", expires_at: "2026-12-14T02:00:00Z" })).toBeNull();
    // 시도 id(attempt_id)가 없거나 UUID가 아니면 거부(verify·replace에 그대로 보낸다)
    expect(parseUpload({ ...base, attempt_id: undefined, uploaded: true, upload_url: null, expires_at: null })).toBeNull();
    expect(parseUpload({ ...base, attempt_id: "x", uploaded: true, upload_url: null, expires_at: null })).toBeNull();
  });

  it("목록(next_cursor는 선택 필드)", () => {
    expect(parseCollectionPage({ items: [collection], next_cursor: null })?.items).toHaveLength(1);
    expect(parseCollectionPage({ items: [collection] })?.next_cursor).toBeNull();
    expect(parseCollectionPage({ items: [collection], next_cursor: "c1" })?.next_cursor).toBe("c1");
    expect(parseCollectionPage({ items: [collection], next_cursor: 3 })).toBeNull();
  });

  it("파싱 결과는 api-client 생성 타입(별칭)이다", () => {
    expectTypeOf(parseCollection).returns.toEqualTypeOf<(Schema<"CollectionSummary"> & { images?: Schema<"Collection">["images"] }) | null>();
    expectTypeOf(parseCreated).returns.toEqualTypeOf<{ collection: Schema<"CollectionSummary"> & { images?: Schema<"Collection">["images"] }; uploads: Schema<"UploadTarget">[] } | null>();
    expectTypeOf(parseUpload).returns.toEqualTypeOf<Schema<"UploadTarget"> | null>();
    expectTypeOf(parseCancelled).returns.toEqualTypeOf<Schema<"CancelledCollection"> | null>();
    // 상세(Collection)는 목록 항목 자리에 그대로 넣을 수 있다
    expectTypeOf<Schema<"Collection">>().toExtend<NonNullable<ReturnType<typeof parseCollection>>>();
  });

  it("contentHref는 UUID만", () => {
    expect(contentHref(ID, ID, "display")).toBe(`/api/v1/admin/collections/${ID}/images/${ID}/content?variant=display`);
    expect(contentHref("../x", ID, "original")).toBeNull();
  });
});
