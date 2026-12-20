import { describe, expect, it } from "vitest";

import { parseCollection, parseImage } from "./collections";
import type { AdminCollection, AdminCollectionImage, Redaction } from "./collections-types";
import { aiReadyCount, buildPutBody, classifyRedactionFailure, imageAiReady, isDirty, parseRedaction, redactionStatus } from "./redaction";

const ID = "33333333-3333-4333-8333-000000000001";
const box = { x: 0.1, y: 0.2, width: 0.3, height: 0.1 };
const red = (over: Partial<Redaction> = {}): Redaction => ({ id: "r1", boxes: [box], no_pii_confirmed: false, redacted_at: "2026-12-20T00:00:00Z", redacted_by_name: "운영자", ...over });
const image = (over: Partial<AdminCollectionImage> = {}) =>
  ({ id: ID, position: 1, status: "VERIFIED", format: "jpeg", byte_size: 1, width: 1, height: 1, sha256: null, verified_at: null, last_rejection: null, redaction: null, ai_ready: false, ...over }) as AdminCollectionImage;

describe("redactionStatus", () => {
  it("영수증: 가린 본 없음 / 상자 있음 / 가릴 정보 없음 확인", () => {
    expect(redactionStatus("RECEIPT", image())).toBe("needed");
    expect(redactionStatus("RECEIPT", image({ redaction: null }))).toBe("needed");
    expect(redactionStatus("RECEIPT", image({ redaction: red() }))).toBe("done");
    expect(redactionStatus("RECEIPT", image({ redaction: red({ boxes: [], no_pii_confirmed: true }) }))).toBe("no_pii");
  });
  it("전단지·가격표는 선택", () => {
    expect(redactionStatus("FLYER", image())).toBe("optional");
    expect(redactionStatus("PRICE_TAG", image({ redaction: red() }))).toBe("applied");
  });
});

describe("AI 전송 준비 n/m", () => {
  const collection = (type: AdminCollection["collection_type"], images: AdminCollectionImage[]) => ({ collection_type: type, images }) as AdminCollection;
  it("서버 ai_ready를 그대로 따른다", () => {
    expect(imageAiReady(image({ ai_ready: true }))).toBe(true);
    expect(imageAiReady(image({ ai_ready: false, redaction: red() }))).toBe(false);
  });
  it("확인된 사진 기준으로 센다", () => {
    const c = collection("RECEIPT", [image({ redaction: red(), ai_ready: true }), image({ id: "x" }), image({ status: "PENDING" })]);
    expect(aiReadyCount(c)).toEqual({ ready: 1, total: 2 });
  });
});

describe("buildPutBody", () => {
  it("상자 0개는 확인이 있어야 저장", () => {
    expect(buildPutBody([], false, null)).toEqual({ ok: false, problem: "need_confirm" });
    expect(buildPutBody([], true, "r1")).toEqual({ ok: true, body: { boxes: [], no_pii_confirmed: true, base_redaction_id: "r1" } });
  });
  it("상자가 있으면 no_pii_confirmed는 항상 false", () => {
    expect(buildPutBody([box], true, null)).toEqual({ ok: true, body: { boxes: [box], no_pii_confirmed: false, base_redaction_id: null } });
  });
  it("경계 밖으로 넘친 부분은 안으로 자른다", () => {
    const out = buildPutBody([{ x: 0.8, y: 0.8, width: 0.4, height: 0.4 }], false, null);
    expect(out.ok && out.body.boxes[0]!.x + out.body.boxes[0]!.width).toBeLessThanOrEqual(1);
  });
  it("얇지만 양수 크기인 상자(서버가 허용)는 그대로 보존한다", () => {
    const thin = { x: 0.55, y: 0.31, width: 0.25, height: 0.004 };
    const out = buildPutBody([box, thin], false, "r1");
    expect(out.ok && out.body.boxes).toEqual([box, thin]);
  });
  it("변환할 수 없는 상자가 있으면 조용히 빼지 않고 저장 전체를 막는다", () => {
    expect(buildPutBody([box, { x: 0.1, y: 0.1, width: 0, height: 0.1 }], false, null)).toEqual({ ok: false, problem: "invalid_box" });
    expect(buildPutBody([{ x: 2, y: 2, width: 0.1, height: 0.1 }], false, null)).toEqual({ ok: false, problem: "invalid_box" });
    expect(buildPutBody([{ x: Number.NaN, y: 0, width: 0.1, height: 0.1 }], false, null)).toEqual({ ok: false, problem: "invalid_box" });
  });
  it("50개 초과는 거부", () => {
    expect(buildPutBody(Array.from({ length: 51 }, () => box), false, null)).toEqual({ ok: false, problem: "too_many" });
    expect(buildPutBody(Array.from({ length: 50 }, () => box), false, null).ok).toBe(true);
  });
});

describe("isDirty", () => {
  it("저장본이 없으면 상자나 확인이 있을 때만", () => {
    expect(isDirty([], false, null)).toBe(false);
    expect(isDirty([box], false, null)).toBe(true);
    expect(isDirty([], true, null)).toBe(true);
  });
  it("저장본과 같으면 변경 없음", () => {
    expect(isDirty([box], false, red())).toBe(false);
    expect(isDirty([], true, red({ boxes: [], no_pii_confirmed: true }))).toBe(false);
    expect(isDirty([{ ...box, x: 0.5 }], false, red())).toBe(true);
    expect(isDirty([], false, red({ boxes: [], no_pii_confirmed: true }))).toBe(true);
  });
});

describe("classifyRedactionFailure", () => {
  const err = (code: string, type: string) => ({ code, details: [{ loc: [], message: "", type }] });
  it("redaction_mismatch는 충돌(자동 재시도 금지), 문구에 응답 유실 안내", () => {
    const f = classifyRedactionFailure(409, err("CONFLICT", "redaction_mismatch"));
    expect(f.kind).toBe("conflict");
    expect(f.message).toContain("다른 화면");
    expect(f.message).toContain("저장된 결과");
  });
  it("그 밖 분류", () => {
    expect(classifyRedactionFailure(409, err("CONFLICT", "not_redactable")).kind).toBe("not_redactable");
    expect(classifyRedactionFailure(409, err("CONFLICT", "retry")).kind).toBe("retry");
    expect(classifyRedactionFailure(422, err("VALIDATION_ERROR", "no_pii_not_confirmed")).kind).toBe("invalid");
    expect(classifyRedactionFailure(422, err("VALIDATION_ERROR", "box_out_of_bounds")).kind).toBe("invalid");
    expect(classifyRedactionFailure(503, err("VERIFY_BUSY", "")).kind).toBe("busy");
    expect(classifyRedactionFailure(503, err("STORAGE_UNAVAILABLE", "")).kind).toBe("unavailable");
    expect(classifyRedactionFailure(403, null).kind).toBe("unknown");
  });
  it("프록시가 만든 503(헤더 시간 초과·연결 단절)과 DATABASE_UNAVAILABLE은 API가 처리했을 수 있어 결과 불명", () => {
    for (const code of ["SERVICE_UNAVAILABLE", "DATABASE_UNAVAILABLE"]) {
      const f = classifyRedactionFailure(503, err(code, ""));
      expect(f.kind).toBe("uncertain");
    }
    expect(classifyRedactionFailure(503, null).kind).toBe("uncertain");
  });
  it("연결 끊김·알 수 없는 5xx는 실패로 단정하지 않는다(결과 불명, 다시 불러와 확인)", () => {
    for (const status of [null, 500, 502]) {
      const f = classifyRedactionFailure(status, null);
      expect(f.kind).toBe("uncertain");
      expect(f.message).toContain("알 수 없어요");
      expect(f.message).not.toContain("저장하지 못했어요");
    }
  });
});

describe("응답 파싱", () => {
  it("parseRedaction: 모양이 틀리면 null", () => {
    expect(parseRedaction(red())).not.toBeNull();
    expect(parseRedaction({ ...red(), boxes: [{ x: "0.1", y: 0, width: 1, height: 1 }] })).toBeNull();
    expect(parseRedaction({ ...red(), no_pii_confirmed: "true" })).toBeNull();
    expect(parseRedaction(null)).toBeNull();
  });
  it("parseImage: redaction(null 가능)·ai_ready는 필수, 모양을 확인한다", () => {
    expect(parseImage(image())).not.toBeNull();
    expect(parseImage({ ...image(), redaction: undefined })).toBeNull();
    expect(parseImage({ ...image(), ai_ready: undefined })).toBeNull();
    expect(parseImage(image({ redaction: red(), ai_ready: true }))).not.toBeNull();
    expect(parseImage(image({ redaction: null }))).not.toBeNull();
    expect(parseImage({ ...image(), redaction: { id: 1 } })).toBeNull();
    expect(parseImage({ ...image(), ai_ready: "yes" })).toBeNull();
  });
  it("parseCollection은 이미지의 redaction을 그대로 둔다", () => {
    const c = parseCollection({
      id: ID, collection_type: "RECEIPT", status: "UPLOADED", store_id: ID, store_name: "마트", image_count: 1, verified_count: 1, created_at: "x",
      redaction_required: true, ai_ready: false, images: [image({ redaction: red() })],
    });
    expect(c?.images?.[0]?.redaction?.id).toBe("r1");
    expect(c?.ai_ready).toBe(false);
  });
});
