/**
 * 브라우저에서 부르는 수집 API(같은 출처 프록시 /api/v1/admin/collections/*)와 Storage 직접 업로드(PUT).
 * - 서버 액션 대신 프록시를 쓰는 이유: 서버 액션은 한 화면에서 한 번에 하나씩 실행돼 이미지별 verify가 줄을 선다
 * - 세션 토큰은 프록시가 서버에서 붙인다(브라우저 JS는 토큰을 모른다)
 * - 서명 업로드 URL은 PUT에만 쓰고 오류 문구·로그·주소창에 남기지 않는다
 */
import { parseErrorBody, sessionStatus, type ApiErrorBody } from "@/lib/admin/api";
import { isUuid } from "@/lib/admin/catalog";
import { parseCancelled, parseCollection, parseCreated, parseImage, parseUpload, type UploadContentType } from "@/lib/admin/collections";
import type { RedactionPutBody } from "@/lib/admin/redaction";
import type { AdminCollection, AdminCollectionImage, CancelledCollection, CollectionCreateBody, CollectionUpload, UploadUrlBody, VerifyBody } from "@/lib/admin/collections-types";

export type CallResult<T> = { ok: true; status: number; data: T } | { ok: false; status: number | null; error: ApiErrorBody | null };

export type CollectionsApi = {
  create(body: CollectionCreateBody, signal?: AbortSignal): Promise<CallResult<{ collection: AdminCollection; uploads: CollectionUpload[] }>>;
  get(collectionId: string, signal?: AbortSignal): Promise<CallResult<AdminCollection>>;
  /**
   * replace=true: 사용자가 이 장에 새 파일을 골랐다. 지금 알고 있는 시도(attemptId)가 서버의 현재 시도와 같을 때만 새 시도·새 URL
   * (다르면 409 attempt_mismatch). replace가 아니면 본문 없이 보내 현재 시도를 안내받는다.
   */
  uploadUrl(collectionId: string, imageId: string, options: { replace: false } | { replace: true; attemptId: string }, signal?: AbortSignal): Promise<CallResult<CollectionUpload>>;
  /** 이 화면이 그 파일을 올린 시도(attemptId)를 검증한다. 서버의 현재 시도와 다르면 409 attempt_mismatch */
  verify(collectionId: string, imageId: string, attemptId: string, signal?: AbortSignal): Promise<CallResult<AdminCollectionImage>>;
  finalize(collectionId: string, signal?: AbortSignal): Promise<CallResult<AdminCollection>>;
  cancel(collectionId: string, signal?: AbortSignal): Promise<CallResult<CancelledCollection>>;
};

const BASE = "/api/v1/admin/collections";
export const BAD_ID: CallResult<never> = { ok: false, status: null, error: null };

type FetchLike = (input: string, init: RequestInit) => Promise<Response>;

export async function call<T>(fetchImpl: FetchLike, method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE", path: string, parse: (data: unknown) => T | null, body?: unknown, signal?: AbortSignal): Promise<CallResult<T>> {
  let response: Response;
  try {
    response = await fetchImpl(`${BASE}${path}`, {
      method,
      headers: body === undefined ? { accept: "application/json" } : { accept: "application/json", "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
      cache: "no-store",
      redirect: "error",
      signal,
    });
  } catch (error) {
    if (signal?.aborted) throw error;
    return { ok: false, status: null, error: null };
  }
  const payload: unknown = await response.json().catch(() => null);
  if (response.ok) {
    const data = parse(payload);
    return data === null ? { ok: false, status: null, error: null } : { ok: true, status: response.status, data };
  }
  const error = parseErrorBody(payload);
  return { ok: false, status: sessionStatus(response.status, error), error };
}

export function createCollectionsApi(fetchImpl: FetchLike = (input, init) => fetch(input, init)): CollectionsApi {
  const ids = (...values: string[]) => values.every(isUuid);
  return {
    create: (body, signal) => call(fetchImpl, "POST", "", parseCreated, body, signal),
    get: (id, signal) => (ids(id) ? call(fetchImpl, "GET", `/${id}`, parseCollection, undefined, signal) : Promise.resolve(BAD_ID)),
    uploadUrl: (id, imageId, options, signal) =>
      ids(id, imageId)
        ? call(
            fetchImpl,
            "POST",
            `/${id}/images/${imageId}/upload-url`,
            parseUpload,
            options.replace ? ({ replace: true, attempt_id: options.attemptId } satisfies UploadUrlBody) : undefined,
            signal,
          )
        : Promise.resolve(BAD_ID),
    verify: (id, imageId, attemptId, signal) =>
      ids(id, imageId, attemptId)
        ? call(fetchImpl, "POST", `/${id}/images/${imageId}/verify`, parseImage, { attempt_id: attemptId } satisfies VerifyBody, signal)
        : Promise.resolve(BAD_ID),
    finalize: (id, signal) => (ids(id) ? call(fetchImpl, "POST", `/${id}/finalize`, parseCollection, undefined, signal) : Promise.resolve(BAD_ID)),
    cancel: (id, signal) => (ids(id) ? call(fetchImpl, "POST", `/${id}/cancel`, parseCancelled, undefined, signal) : Promise.resolve(BAD_ID)),
  };
}

/** 영수증 가리기(T12, contract 5.6.2). 업로드 컨트롤러와 따로 둔다(편집 화면만 쓴다). */
export type RedactionApi = {
  /** 응답은 갱신된 이미지 항목. 409 redaction_mismatch는 자동 재시도하지 않는다. */
  putRedaction(collectionId: string, imageId: string, body: RedactionPutBody, signal?: AbortSignal): Promise<CallResult<AdminCollectionImage>>;
  /** 가림 해제. base_redaction_id(현재 가린 본 id)는 필수 */
  deleteRedaction(collectionId: string, imageId: string, baseRedactionId: string, signal?: AbortSignal): Promise<CallResult<AdminCollectionImage>>;
};

export function createRedactionApi(fetchImpl: FetchLike = (input, init) => fetch(input, init)): RedactionApi {
  const ids = (...values: string[]) => values.every(isUuid);
  return {
    putRedaction: (id, imageId, body, signal) =>
      ids(id, imageId) && (body.base_redaction_id === null || isUuid(body.base_redaction_id))
        ? call(fetchImpl, "PUT", `/${id}/images/${imageId}/redaction`, parseImage, body, signal)
        : Promise.resolve(BAD_ID),
    deleteRedaction: (id, imageId, baseRedactionId, signal) =>
      ids(id, imageId, baseRedactionId)
        ? call(fetchImpl, "DELETE", `/${id}/images/${imageId}/redaction?base_redaction_id=${baseRedactionId}`, parseImage, undefined, signal)
        : Promise.resolve(BAD_ID),
  };
}

// ───────────────────────────── Storage PUT ─────────────────────────────

/**
 * status null = 네트워크 오류(연결 끊김·CORS·CSP 차단).
 * storageCode: Storage 오류 본문의 statusCode(문자열 숫자). 로컬 storage-api는 실패를 모두 HTTP 400으로 주고
 * 원인(400 토큰·413 크기·415 형식·409 중복)은 본문에만 있다(contract 5.5.2, claude-2 실측). 본문이 없으면 null.
 */
export type PutResult = { status: number | null; storageCode?: number | null };

/** Storage 오류 본문에서 statusCode만 꺼낸다(다른 값·메시지는 보지 않는다). */
export function storageCodeOf(text: string): number | null {
  if (!text) return null;
  try {
    const body: unknown = JSON.parse(text);
    const code = typeof body === "object" && body !== null ? (body as { statusCode?: unknown }).statusCode : undefined;
    const value = typeof code === "number" ? code : typeof code === "string" && /^[0-9]{3}$/.test(code) ? Number(code) : null;
    return value !== null && value >= 400 && value <= 599 ? value : null;
  } catch {
    return null;
  }
}

export type PutFile = (
  uploadUrl: string,
  file: Blob,
  contentType: UploadContentType,
  onProgress: (loaded: number, total: number) => void,
  signal: AbortSignal,
) => Promise<PutResult>;

/**
 * 서명 URL에 파일 바이트를 그대로 PUT(멀티파트 아님, x-upsert 없음). 진행률 때문에 XMLHttpRequest를 쓴다(fetch는 업로드 진행률이 없다).
 * 쿠키·Authorization은 보내지 않는다(서명 토큰이 쿼리에 있다).
 */
export const putFileWithXhr: PutFile = (uploadUrl, file, contentType, onProgress, signal) =>
  new Promise<PutResult>((resolve, reject) => {
    if (signal.aborted) return reject(signal.reason);
    const xhr = new XMLHttpRequest();
    const onAbort = () => xhr.abort();
    signal.addEventListener("abort", onAbort, { once: true });
    xhr.open("PUT", uploadUrl);
    xhr.withCredentials = false;
    xhr.setRequestHeader("content-type", contentType);
    xhr.upload.onprogress = (event) => onProgress(event.loaded, event.lengthComputable ? event.total : file.size);
    xhr.onload = () => {
      signal.removeEventListener("abort", onAbort);
      const failed = xhr.status < 200 || xhr.status >= 300;
      resolve({ status: xhr.status, storageCode: failed ? storageCodeOf(xhr.responseText) : null });
    };
    xhr.onerror = () => {
      signal.removeEventListener("abort", onAbort);
      resolve({ status: null });
    };
    xhr.ontimeout = xhr.onerror;
    xhr.onabort = () => {
      signal.removeEventListener("abort", onAbort);
      reject(signal.reason ?? new DOMException("aborted", "AbortError"));
    };
    xhr.send(file);
  });
