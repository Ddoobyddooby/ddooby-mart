import { expect, it, vi } from "vitest";

import { isMissingPage } from "./missing-page";

const ID = "00000000-0000-4000-8000-000000000001";
const baseUrl = new URL("http://api.test");
const answer = (status: number) => vi.fn<typeof fetch>(async () => new Response(null, { status }));

it("API가 404로 답한 상품·마트만 없는 화면이다", async () => {
  for (const kind of ["products", "stores"]) {
    const fetcher = answer(404);
    expect(await isMissingPage(`/${kind}/${ID}`, { baseUrl, fetcher })).toBe(true);
    expect(String(fetcher.mock.calls[0]![0])).toBe(`http://api.test/api/v1/${kind}/${ID}`);
    for (const status of [200, 422, 429, 500, 503]) expect(await isMissingPage(`/${kind}/${ID}`, { baseUrl, fetcher: answer(status) })).toBe(false);
  }
});

it("읽지 못하면 없다고 하지 않는다", async () => {
  const fetcher = vi.fn<typeof fetch>().mockRejectedValue(new DOMException("", "TimeoutError"));
  expect(await isMissingPage(`/products/${ID}`, { baseUrl, fetcher })).toBe(false);
  expect(await isMissingPage(`/products/${ID}`, { baseUrl: null, fetcher })).toBe(false);
});

it("UUID가 아니면 묻지 않고 없는 화면이고, 행사와 다른 화면은 묻지 않는다", async () => {
  const fetcher = answer(404);
  for (const path of ["/products/not-a-uuid", "/stores/foo.bar", "/events/%2e"]) expect(await isMissingPage(path, { baseUrl, fetcher })).toBe(true);
  // 끝난 행사와 없는 행사는 API가 구분하지 않는다
  for (const path of [`/events/${ID}`, "/", "/stores", "/events/", "/price-check/scan", `/products/${ID}/more`]) expect(await isMissingPage(path, { baseUrl, fetcher })).toBe(false);
  expect(fetcher).not.toHaveBeenCalled();
});
