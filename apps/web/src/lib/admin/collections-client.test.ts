import { describe, expect, it, vi } from "vitest";

import { createCollectionsApi, createRedactionApi } from "./collections-client";

const C = "11111111-1111-4111-8111-111111111111";
const I = "33333333-3333-4333-8333-000000000001";
const A = "55555555-5555-4555-8555-000000000100";

function recorder(body: unknown = {}) {
  const fetchImpl = vi.fn<(input: string, init: RequestInit) => Promise<Response>>(async () => new Response(JSON.stringify(body), { status: 409, headers: { "content-type": "application/json" } }));
  return { fetchImpl, api: { ...createCollectionsApi(fetchImpl), ...createRedactionApi(fetchImpl) } };
}

describe("수집 API 요청 본문(시도 id 계약)", () => {
  it("verify는 이 화면이 올린 시도 id를 본문으로 보낸다", async () => {
    const { fetchImpl, api } = recorder();
    await api.verify(C, I, A);
    const [url, init] = fetchImpl.mock.calls[0]!;
    expect(url).toBe(`/api/v1/admin/collections/${C}/images/${I}/verify`);
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ attempt_id: A });
  });

  it("replace는 지금 알고 있는 시도 id와 함께, replace가 아니면 본문 없이", async () => {
    const { fetchImpl, api } = recorder();
    await api.uploadUrl(C, I, { replace: true, attemptId: A });
    await api.uploadUrl(C, I, { replace: false });
    expect(JSON.parse(String(fetchImpl.mock.calls[0]![1].body))).toEqual({ replace: true, attempt_id: A });
    expect(fetchImpl.mock.calls[1]![1].body).toBeUndefined();
  });

  it("UUID가 아닌 시도 id로는 부르지 않는다", async () => {
    const { fetchImpl, api } = recorder();
    const result = await api.verify(C, I, "../x");
    expect(result.ok).toBe(false);
    expect(fetchImpl).not.toHaveBeenCalled();
  });
});

describe("영수증 가리기 요청(T12)", () => {
  const R = "66666666-6666-4666-8666-000000000001";
  const box = { x: 0.1, y: 0.2, width: 0.3, height: 0.1 };

  it("PUT은 상자·확인·기준 가린 본 id를 본문으로 보낸다", async () => {
    const { fetchImpl, api } = recorder();
    await api.putRedaction(C, I, { boxes: [box], no_pii_confirmed: false, base_redaction_id: R });
    const [url, init] = fetchImpl.mock.calls[0]!;
    expect(url).toBe(`/api/v1/admin/collections/${C}/images/${I}/redaction`);
    expect(init.method).toBe("PUT");
    expect(JSON.parse(String(init.body))).toEqual({ boxes: [box], no_pii_confirmed: false, base_redaction_id: R });
  });

  it("처음 저장은 base_redaction_id가 null", async () => {
    const { fetchImpl, api } = recorder();
    await api.putRedaction(C, I, { boxes: [], no_pii_confirmed: true, base_redaction_id: null });
    expect(JSON.parse(String(fetchImpl.mock.calls[0]![1].body)).base_redaction_id).toBeNull();
  });

  it("DELETE는 base_redaction_id를 쿼리로 보내고 본문은 없다", async () => {
    const { fetchImpl, api } = recorder();
    await api.deleteRedaction(C, I, R);
    const [url, init] = fetchImpl.mock.calls[0]!;
    expect(url).toBe(`/api/v1/admin/collections/${C}/images/${I}/redaction?base_redaction_id=${R}`);
    expect(init.method).toBe("DELETE");
    expect(init.body).toBeUndefined();
  });

  it("UUID가 아닌 값으로는 부르지 않는다", async () => {
    const { fetchImpl, api } = recorder();
    expect((await api.deleteRedaction(C, I, "x&y=1")).ok).toBe(false);
    expect((await api.putRedaction(C, I, { boxes: [], no_pii_confirmed: true, base_redaction_id: "../" })).ok).toBe(false);
    expect(fetchImpl).not.toHaveBeenCalled();
  });
});
