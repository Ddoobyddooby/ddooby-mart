/**
 * 수집 이미지 업로드(T11, contract 5.5) — 화면·브라우저 공통 순수 함수와 타입.
 * - 필드 이름은 API 그대로(snake_case, contract 1절 "클라이언트에서 다시 바꾸지 않는다")
 * - 브라우저 쪽 크기·장수·형식 확인은 안내용이다. 최종 판정은 API verify(5.5.2)
 * - 서명 업로드 URL·토큰은 화면 문구·로그·주소창에 넣지 않는다(5.5.1)
 */
import type { ApiErrorBody } from "@/lib/admin/api";
import { UUID_PATTERN, isUuid } from "@/lib/admin/catalog";
import { parseRedaction } from "@/lib/admin/redaction";
import type { CollectionType, CollectionStatus, ImageStatus, ImageFormat, AdminCollection, AdminCollectionImage, CancelledCollection, CollectionUpload, RejectionType } from "@/lib/admin/collections-types";

export type { CollectionType, CollectionStatus, ImageStatus, ImageFormat, AdminCollection, AdminCollectionImage, CollectionUpload, RejectionType };

// ───────────────────────────── 제한값(contract 5.5.1) ─────────────────────────────

export const MAX_FILE_BYTES = 15 * 1024 * 1024; // 15,728,640 — 버킷 file_size_limit과 같은 값
export const MIN_IMAGES = 1;
export const MAX_IMAGES = 10;

export const COLLECTION_TYPES = ["FLYER", "RECEIPT", "PRICE_TAG"] as const satisfies readonly CollectionType[];
export const COLLECTION_TYPE_LABELS: Record<CollectionType, string> = { FLYER: "전단지", RECEIPT: "영수증", PRICE_TAG: "가격표" };
export const COLLECTION_TYPE_HINTS: Record<CollectionType, string> = {
  FLYER: "여러 페이지면 한 번에 모두 골라 주세요.",
  RECEIPT: "영수증 전체가 보이게 찍어 주세요.",
  PRICE_TAG: "가격과 상품명이 함께 보이게 찍어 주세요.",
};
// PROCESSING·PENDING_REVIEW·FAILED는 AI 추출(T13) 상태. 검수 화면은 T16
export const COLLECTION_STATUSES = ["UPLOADING", "UPLOADED", "PROCESSING", "PENDING_REVIEW", "FAILED", "CANCELLED", "REJECTED", "COMPLETED"] as const satisfies readonly CollectionStatus[];
export const COLLECTION_STATUS_LABELS: Record<CollectionStatus, string> = {
  UPLOADING: "올리는 중",
  UPLOADED: "올림 완료",
  PROCESSING: "AI 추출 중",
  PENDING_REVIEW: "검수 대기",
  FAILED: "추출 실패",
  CANCELLED: "취소됨",
  REJECTED: "반려됨",
  COMPLETED: "검수 완료",
};

/** PUT Content-Type으로 보낼 수 있는 값(contract 5.5.2 "웹 업로드 규칙"). 버킷 allowed_mime_types와 같다. */
export const UPLOAD_CONTENT_TYPES = ["image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"] as const;
export type UploadContentType = (typeof UPLOAD_CONTENT_TYPES)[number];

const EXTENSION_TYPES: Record<string, UploadContentType> = {
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  png: "image/png",
  webp: "image/webp",
  heic: "image/heic",
  heif: "image/heif",
};

/** 파일 선택 창의 accept(형식 안내용. 확장자도 넣어야 HEIC가 형식 없이 오는 브라우저에서 고를 수 있다). */
export const FILE_ACCEPT = [...UPLOAD_CONTENT_TYPES, ".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"].join(",");

export const IDEMPOTENCY_KEY_PATTERN = /^[A-Za-z0-9._:-]{8,128}$/;

// ───────────────────────────── 브라우저 쪽 확인(안내용) ─────────────────────────────

export type LocalFile = { name: string; size: number; type: string };

export type FileProblem = "empty" | "too_large" | "unsupported_type" | "unknown_type";

/**
 * PUT에 쓸 Content-Type. 브라우저가 준 형식이 허용 목록이면 그대로, 비었으면(HEIC에서 흔함) 확장자로.
 * 형식이 있는데 허용 밖(GIF·AVIF 등)이면 unsupported_type, 둘 다 모르면 unknown_type(올리지 않고 안내).
 * 파일 이름은 여기서 확장자만 보고 어디에도 보내지 않는다(contract 5.5.2).
 */
export function resolveContentType(file: Pick<LocalFile, "name" | "type">): { ok: true; contentType: UploadContentType } | { ok: false; problem: "unsupported_type" | "unknown_type" } {
  const type = file.type.trim().toLowerCase();
  if ((UPLOAD_CONTENT_TYPES as readonly string[]).includes(type)) return { ok: true, contentType: type as UploadContentType };
  if (type !== "" && type !== "application/octet-stream") return { ok: false, problem: "unsupported_type" };
  const dot = file.name.lastIndexOf(".");
  const extension = dot >= 0 ? file.name.slice(dot + 1).toLowerCase() : "";
  const byExtension = EXTENSION_TYPES[extension];
  if (byExtension) return { ok: true, contentType: byExtension };
  return { ok: false, problem: type === "" ? "unknown_type" : "unsupported_type" };
}

export type FileCheck = { ok: true; contentType: UploadContentType } | { ok: false; problem: FileProblem };

export function checkFile(file: LocalFile): FileCheck {
  if (file.size <= 0) return { ok: false, problem: "empty" };
  if (file.size > MAX_FILE_BYTES) return { ok: false, problem: "too_large" };
  const resolved = resolveContentType(file);
  return resolved.ok ? resolved : { ok: false, problem: resolved.problem };
}

export const FILE_PROBLEM_MESSAGES: Record<FileProblem, string> = {
  empty: "빈 파일이에요. 다른 파일을 골라 주세요.",
  too_large: "15MB를 넘어요. 더 작은 사진을 골라 주세요.",
  unsupported_type: "JPEG·PNG·WebP·HEIC 사진만 올릴 수 있어요.",
  unknown_type: "형식을 알 수 없는 파일이에요. JPEG·PNG·WebP·HEIC 사진을 골라 주세요.",
};

export type SelectionCheck = { ok: true } | { ok: false; problem: "none" | "too_many" };

/** 장수 확인(1~10). 파일별 문제는 checkFile로 따로 본다. */
export function checkSelection(count: number): SelectionCheck {
  if (count < MIN_IMAGES) return { ok: false, problem: "none" };
  if (count > MAX_IMAGES) return { ok: false, problem: "too_many" };
  return { ok: true };
}

export const SELECTION_PROBLEM_MESSAGES: Record<"none" | "too_many", string> = {
  none: "사진을 1장 이상 골라 주세요.",
  too_many: `한 번에 ${MAX_IMAGES}장까지 올릴 수 있어요. 나머지는 새 수집으로 올려 주세요.`,
};

// ───────────────────────────── 서명 URL ─────────────────────────────

/**
 * API가 준 서명 업로드 URL이 이 앱이 아는 Storage 출처(NEXT_PUBLIC_SUPABASE_URL)의 업로드 경로인지.
 * 아니면 올리지 않는다(CSP connect-src에도 이 출처만 있다). 와일드카드·다른 호스트·http↔https 혼동을 막는다.
 */
export function isTrustedUploadUrl(uploadUrl: string, storageOrigin: string | null): boolean {
  if (!storageOrigin) return false;
  try {
    const url = new URL(uploadUrl);
    if (url.origin !== storageOrigin) return false;
    if (url.username || url.password) return false;
    return url.pathname.startsWith("/storage/v1/object/upload/sign/collection-images/");
  } catch {
    return false;
  }
}

/** NEXT_PUBLIC_SUPABASE_URL에서 출처만(경로·쿼리 없이). http(s)가 아니면 null. */
export function storageOriginOf(supabaseUrl: string | null | undefined): string | null {
  if (!supabaseUrl) return null;
  try {
    const url = new URL(supabaseUrl);
    if (url.protocol !== "http:" && url.protocol !== "https:") return null;
    return url.origin;
  } catch {
    return null;
  }
}

/** 서명 URL을 다시 받아야 하는지(만료 1분 전부터). expires_at이 깨졌으면 다시 받는다. */
export const TICKET_MARGIN_MS = 60_000;
export function ticketExpired(expiresAt: string | null, now: number): boolean {
  if (expiresAt === null) return true;
  const at = Date.parse(expiresAt);
  return Number.isNaN(at) || now >= at - TICKET_MARGIN_MS;
}

// ───────────────────────────── 응답 파싱(모양 확인) ─────────────────────────────

const COLLECTION_ID_PATTERN = UUID_PATTERN;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const isStringOrNull = (value: unknown) => value === null || typeof value === "string";
const isIntOrNull = (value: unknown) => value === null || Number.isInteger(value);

export function parseImage(raw: unknown): AdminCollectionImage | null {
  if (!isRecord(raw) || !isUuid(raw.id) || !Number.isInteger(raw.position)) return null;
  if (raw.status !== "PENDING" && raw.status !== "VERIFIED") return null;
  if (!isStringOrNull(raw.format) || !isIntOrNull(raw.byte_size) || !isIntOrNull(raw.width) || !isIntOrNull(raw.height)) return null;
  if (!isStringOrNull(raw.sha256) || !isStringOrNull(raw.verified_at) || !isStringOrNull(raw.last_rejection)) return null;
  // T12 필드(contract 5.6.3): 항상 온다(redaction은 없으면 null)
  if (typeof raw.ai_ready !== "boolean" || raw.redaction === undefined) return null;
  if (raw.redaction !== null && parseRedaction(raw.redaction) === null) return null;
  return raw as unknown as AdminCollectionImage;
}

/** 수집 1건. images는 상세·변경 응답에만 있다(목록 항목에는 없음). */
export function parseCollection(raw: unknown): AdminCollection | null {
  if (!isRecord(raw) || typeof raw.id !== "string" || !COLLECTION_ID_PATTERN.test(raw.id)) return null;
  if (!(COLLECTION_TYPES as readonly unknown[]).includes(raw.collection_type)) return null;
  if (!(COLLECTION_STATUSES as readonly unknown[]).includes(raw.status)) return null;
  if (!isUuid(raw.store_id) || typeof raw.store_name !== "string") return null;
  if (!Number.isInteger(raw.image_count) || !Number.isInteger(raw.verified_count)) return null;
  if (typeof raw.created_at !== "string") return null;
  if (raw.images !== undefined) {
    if (!Array.isArray(raw.images)) return null;
    const images = raw.images.map(parseImage);
    if (images.some((image) => image === null)) return null;
    return { ...(raw as unknown as AdminCollection), images: [...(images as AdminCollectionImage[])].sort((a, b) => a.position - b.position) };
  }
  return raw as unknown as AdminCollection;
}

export function parseUpload(raw: unknown): CollectionUpload | null {
  if (!isRecord(raw) || !isUuid(raw.image_id) || !Number.isInteger(raw.position)) return null;
  if (typeof raw.uploaded !== "boolean" || !isUuid(raw.attempt_id)) return null;
  // uploaded=true: 원본이 이미 있다(URL·만료 없음, verify만) / false: 서명 URL로 PUT
  if (raw.uploaded) {
    if (raw.upload_url != null || raw.expires_at != null) return null;
    return { ...(raw as unknown as CollectionUpload), upload_url: null, expires_at: null };
  }
  if (typeof raw.upload_url !== "string" || typeof raw.expires_at !== "string") return null;
  return raw as unknown as CollectionUpload;
}

export function parseCancelled(raw: unknown): CancelledCollection | null {
  if (!isRecord(raw) || typeof raw.objects_deleted !== "boolean") return null;
  const collection = parseCollection(raw);
  if (!collection?.images) return null;
  return { ...collection, images: collection.images, objects_deleted: raw.objects_deleted };
}

export function parseCreated(raw: unknown): { collection: AdminCollection; uploads: CollectionUpload[] } | null {
  if (!isRecord(raw) || !Array.isArray(raw.uploads)) return null;
  const collection = parseCollection(raw.collection);
  if (!collection || !collection.images) return null;
  const uploads = raw.uploads.map(parseUpload);
  if (uploads.some((upload) => upload === null)) return null;
  return { collection, uploads: uploads as CollectionUpload[] };
}

export type CollectionPage = { items: AdminCollection[]; next_cursor: string | null };

export function parseCollectionPage(raw: unknown): CollectionPage | null {
  if (!isRecord(raw) || !Array.isArray(raw.items)) return null;
  // next_cursor는 OpenAPI에서 선택 필드(없으면 마지막 쪽)
  const nextCursor = raw.next_cursor ?? null;
  if (nextCursor !== null && typeof nextCursor !== "string") return null;
  const items = raw.items.map(parseCollection);
  if (items.some((item) => item === null)) return null;
  return { items: items as AdminCollection[], next_cursor: nextCursor };
}

// ───────────────────────────── 오류 → 화면 문구 ─────────────────────────────

/** verify 거부 type(contract 5.5.3). 같은 바이트는 같은 결과라 다른 파일을 골라야 한다. */
export const REJECTION_TYPES = ["file_too_large", "too_many_pixels", "unsupported_format", "animated", "undecodable", "duplicate_image"] as const satisfies readonly RejectionType[];

export const REJECTION_MESSAGES: Record<RejectionType, string> = {
  file_too_large: "15MB를 넘어요. 더 작은 사진을 골라 주세요.",
  too_many_pixels: "해상도가 너무 커요(5천만 화소까지). 카메라의 기본 화질로 찍은 사진을 골라 주세요.",
  unsupported_format: "JPEG·PNG·WebP·HEIC 사진만 올릴 수 있어요.",
  animated: "움직이는 이미지는 올릴 수 없어요.",
  undecodable: "사진이 깨졌거나 읽을 수 없어요. 다른 파일을 골라 주세요.",
  duplicate_image: "이미 올린 사진이에요.",
};

export function isRejectionType(value: unknown): value is RejectionType {
  return typeof value === "string" && (REJECTION_TYPES as readonly string[]).includes(value);
}

/** 오류 본문에서 첫 상세의 type(없으면 null). */
export function errorType(error: ApiErrorBody | null): string | null {
  return error?.details[0]?.type ?? null;
}

/** 새 멱등 키(수집 생성 1회 시도 단위. 네트워크 오류로 다시 보낼 때는 같은 키). */
export function newIdempotencyKey(): string {
  return `collection:${crypto.randomUUID()}`;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes}B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)}KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)}MB`;
}

/** 원본 내려받기·보기용 이미지 주소(같은 출처 프록시). 형식이 틀린 id면 null. */
export function contentHref(collectionId: string, imageId: string, variant: "display" | "original" | "redacted"): string | null {
  if (!isUuid(collectionId) || !isUuid(imageId)) return null;
  return `/api/v1/admin/collections/${collectionId}/images/${imageId}/content?variant=${variant}`;
}
