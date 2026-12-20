import { describe, expect, it } from "vitest";

import { parseCollection, parseImage } from "./collections";
import type { AdminCollection, AdminCollectionImage, Redaction } from "./collections-types";
import { aiReadyCount, buildPutBody, classifyRedactionFailure, imageAiReady, isDirty, parseRedaction, redactionStatus } from "./redaction";

const ID = "33333333-3333-4333-8333-000000000001";
const box = { x: 0.1, y: 0.2, width: 0.3, height: 0.1 };
const red = (over: Partial<Redaction> = {}): Redaction => ({ id: "r1", boxes: [box], no_pii_confirmed: false, redacted_at: "2026-12-20T00:00:00Z", redacted_by_name: "운영자", ...over });
const image = (over: Partial<AdminCollectionImage> = {}) =>
  ({ id: ID, position: 1, status: "VERIFIED", format: "jpeg", byte_size: 1, width: 1, height: 1, sha256: null, verified_at: null, last_rejection: null, ...over }) as AdminCollectionImage;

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
  it("서버 ai_ready를 따른다", () => {
    expect(imageAiReady("RECEIPT", image({ ai_ready: true }))).toBe(true);
    expect(imageAiReady("RECEIPT", image({ ai_ready: false, redaction: red() }))).toBe(false);
  });
  it("없으면 같은 규칙으로 계산: 영수증은 가린 본 필요, 그 밖은 확인만", () => {
    expect(imageAiReady("RECEIPT", image())).toBe(false);
    expect(imageAiReady("RECEIPT", image({ redaction: red() }))).toBe(true);
    expect(imageAiReady("FLYER", image())).toBe(true);
    expect(imageAiReady("FLYER", image({ status: "PENDING" }))).toBe(false);
  });
  it("확인된 사진 기준으로 센다", () => {
    const c = collection("RECEIPT", [image({ redaction: red() }), image({ id: "x" }), image({ status: "PENDING" })]);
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
  it("경계 밖은 안으로 자르고 크기 0은 버린다(→ 0개면 확인 필요)", () => {
    const out = buildPutBody([{ x: 0.8, y: 0.8, width: 0.4, height: 0.4 }], false, null);
    expect(out.ok && out.body.boxes[0]!.x + out.body.boxes[0]!.width).toBeLessThanOrEqual(1);
    expect(buildPutBody([{ x: 2, y: 2, width: 0.1, height: 0.1 }], false, null)).toEqual({ ok: false, problem: "need_confirm" });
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
    expect(classifyRedactionFailure(null, null).kind).toBe("unavailable");
    expect(classifyRedactionFailure(500, null).kind).toBe("unknown");
  });
});

describe("응답 파싱", () => {
  it("parseRedaction: 모양이 틀리면 null", () => {
    expect(parseRedaction(red())).not.toBeNull();
    expect(parseRedaction({ ...red(), boxes: [{ x: "0.1", y: 0, width: 1, height: 1 }] })).toBeNull();
    expect(parseRedaction({ ...red(), no_pii_confirmed: "true" })).toBeNull();
    expect(parseRedaction(null)).toBeNull();
  });
  it("parseImage: redaction·ai_ready가 없어도 되고, 있으면 모양을 확인한다", () => {
    expect(parseImage(image())).not.toBeNull();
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
