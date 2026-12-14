/**
 * 수집 API 타입(contract 5.5.2). `@ddooby-mart/api-client` 생성 타입의 별칭이다(필드 이름은 API 그대로, snake_case).
 * 응답은 lib/admin/collections.ts의 parse* 로 모양을 가볍게 확인한 뒤 이 타입으로 넘긴다.
 */
import type { Schema } from "@ddooby-mart/api-client";

export type AdminCollectionImage = Schema<"CollectionImage">;
/** 목록 항목(CollectionSummary)과 상세(Collection = 요약 + images)를 함께 다룬다. images는 상세·변경 응답에만 있다. */
export type AdminCollection = Schema<"CollectionSummary"> & Partial<Pick<Schema<"Collection">, "images">>;
/** 취소 응답: 수집 + objects_deleted(이번 요청에서 Storage 객체 삭제까지 됐는지. false = 취소는 됐고 삭제는 나중에) */
export type CancelledCollection = Schema<"CancelledCollection">;
/** 업로드 대상. uploaded=true면 원본이 이미 있어 URL·만료 없이 verify만 한다(이어 올리기) */
// TODO(rebase): API 7차 push 뒤 생성 타입(attempt_id 포함)으로 바로 쓴다
export type CollectionUpload = Schema<"UploadTarget"> & { attempt_id: string };
export type UploadUrlBody = Schema<"UploadUrlRequest"> & { attempt_id?: string };
export type VerifyBody = { attempt_id: string };
export type CollectionCreateBody = Schema<"CollectionCreate">;
export type CollectionCreatedBody = Schema<"CollectionCreated">;
export type CollectionPageBody = Schema<"CursorPage_CollectionSummary_">;

export type CollectionType = AdminCollection["collection_type"];
export type CollectionStatus = AdminCollection["status"];
export type ImageStatus = AdminCollectionImage["status"];
export type ImageFormat = NonNullable<AdminCollectionImage["format"]>;
export type RejectionType = NonNullable<AdminCollectionImage["last_rejection"]>;
