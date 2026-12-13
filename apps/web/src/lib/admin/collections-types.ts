/**
 * 수집 API 타입(contract 5.5.2 "응답 모양"). 필드 이름은 API 그대로.
 *
 * TODO(T11 API 병합 뒤): 이 파일의 객체 타입을 `@ddooby-mart/api-client`의 생성 타입(`Schema<"…">`)으로 바꾼다.
 * API 구현(feat/T11-collections)이 아직 OpenAPI 스냅숏에 없어 계약 초안대로 적어 둔 것이다.
 */

export type CollectionType = "FLYER" | "RECEIPT" | "PRICE_TAG";
export type CollectionStatus = "UPLOADING" | "UPLOADED" | "CANCELLED";
export type ImageStatus = "PENDING" | "VERIFIED";
export type ImageFormat = "JPEG" | "PNG" | "WEBP" | "HEIC";

export type AdminCollectionImage = {
  id: string;
  position: number;
  status: ImageStatus;
  format: ImageFormat | null;
  byte_size: number | null;
  width: number | null;
  height: number | null;
  sha256: string | null;
  verified_at: string | null;
  last_rejection: string | null;
};

export type AdminCollection = {
  id: string;
  collection_type: CollectionType;
  store_id: string;
  store_name: string;
  status: CollectionStatus;
  image_count: number;
  verified_count: number;
  created_by_name: string | null;
  created_at: string;
  updated_at: string;
  uploaded_at: string | null;
  cancelled_at: string | null;
  review_completed_at: string | null;
  originals_delete_after: string | null;
  /** 상세·생성·verify 외 변경 응답에만 있다. 목록 항목에는 없다. */
  images?: AdminCollectionImage[];
};

export type CollectionUpload = {
  image_id: string;
  position: number;
  upload_url: string;
  expires_at: string;
};

export type CollectionCreateBody = {
  collection_type: CollectionType;
  store_id: string;
  image_count: number;
  idempotency_key: string;
};
