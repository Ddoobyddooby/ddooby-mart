/**
 * 수집 API 타입(contract 5.5.2). `@ddooby-mart/api-client` 생성 타입의 별칭이다(필드 이름은 API 그대로, snake_case).
 * 응답은 lib/admin/collections.ts의 parse* 로 모양을 가볍게 확인한 뒤 이 타입으로 넘긴다.
 */
import type { Schema } from "@ddooby-mart/api-client";

/** 가린 본 정보(contract 5.6.3). boxes는 요청한 값 그대로(display 기준 0~1). 생성 타입이 들어오면 거기에 맞춘다. */
export type Redaction = {
  id: string;
  boxes: { x: number; y: number; width: number; height: number }[];
  no_pii_confirmed: boolean;
  redacted_at: string;
  redacted_by_name: string | null;
};
/** redaction: 가린 본 없으면 null. ai_ready: 표시용(외부 전송 허용의 진짜 판정은 서버가 매번 다시 한다, contract 5.6.5) */
export type AdminCollectionImage = Schema<"CollectionImage"> & { redaction?: Redaction | null; ai_ready?: boolean };
/** 목록 항목(CollectionSummary)과 상세(Collection = 요약 + images)를 함께 다룬다. images는 상세·변경 응답에만 있다. */
export type AdminCollection = Schema<"CollectionSummary"> & { images?: AdminCollectionImage[]; redaction_required?: boolean; ai_ready?: boolean };
/** 취소 응답: 수집 + objects_deleted(이번 요청에서 Storage 객체 삭제까지 됐는지. false = 취소는 됐고 삭제는 나중에) */
export type CancelledCollection = Schema<"CancelledCollection">;
/** 업로드 대상. uploaded=true면 원본이 이미 있어 URL·만료 없이 verify만 한다(이어 올리기) */
export type CollectionUpload = Schema<"UploadTarget">;
export type UploadUrlBody = Schema<"UploadUrlRequest">;
export type VerifyBody = Schema<"VerifyRequest">;
export type CollectionCreateBody = Schema<"CollectionCreate">;
export type CollectionCreatedBody = Schema<"CollectionCreated">;
export type CollectionPageBody = Schema<"CursorPage_CollectionSummary_">;

export type CollectionType = AdminCollection["collection_type"];
export type CollectionStatus = AdminCollection["status"];
export type ImageStatus = AdminCollectionImage["status"];
export type ImageFormat = NonNullable<AdminCollectionImage["format"]>;
export type RejectionType = NonNullable<AdminCollectionImage["last_rejection"]>;
