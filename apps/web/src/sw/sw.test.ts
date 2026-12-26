import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { runInNewContext } from "node:vm";
import { beforeEach, describe, expect, it, vi } from "vitest";

const SOURCE = readFileSync(fileURLToPath(new URL("./sw.js", import.meta.url)), "utf8");
const ORIGIN = "https://web.test";
const HTML = `<link href="/_next/static/css/a.css"/><script src="/_next/static/chunks/b.js"></script><script>push("[\\"/_next/static/chunks/c.js\\",\\"/_next/static/chunks/b.js\\"]")</script>`;

type Req = { url: string; method: string; mode: string; referrer: string };
const req = (path: string, extra: Partial<Req> = {}): Req => ({ url: new URL(path, ORIGIN).href, method: "GET", mode: "cors", referrer: `${ORIGIN}/`, ...extra });
const go = (path: string) => req(path, { mode: "navigate" });
/** 실제 응답은 type이 basic이다. Node의 Response는 default라 바꿔 둔다 */
const basic = (body: string, status = 200) => Object.defineProperty(new Response(body, { status }), "type", { value: "basic" });

const network = vi.fn<(input: string | Req, init?: RequestInit) => Promise<Response>>();
let stores: Map<string, Map<string, Response>>;

/** 배포된 /sw.js와 같은 파일을 돌린다. `caches`는 여러 버전이 나눠 쓴다. */
function start(build: string) {
  const handlers: Record<string, (event: object) => void> = {};
  const urlOf = (input: string | Req) => new URL(typeof input === "string" ? input : input.url, ORIGIN).href;
  const open = async (name: string) => {
    const store = stores.get(name) ?? stores.set(name, new Map()).get(name)!;
    return {
      match: async (input: string | Req) => store.get(urlOf(input))?.clone(),
      put: async (input: string | Req, response: Response) => void store.set(urlOf(input), response),
      addAll: async (urls: string[]) => {
        for (const url of urls) {
          const response = await network(url);
          if (!response.ok) throw new TypeError("addAll");
          store.set(urlOf(url), response);
        }
      },
    };
  };
  const claim = vi.fn(async () => undefined);
  const self = { location: { origin: ORIGIN }, clients: { claim }, addEventListener: (type: string, handler: (event: object) => void) => (handlers[type] = handler) };
  const caches = { open, keys: async () => [...stores.keys()], delete: async (name: string) => stores.delete(name) };
  runInNewContext(SOURCE.replace("__BUILD_ID__", build), { self, caches, fetch: network, URL, Set, Promise, Error });
  const lifecycle = async (type: string) => {
    let work: Promise<unknown> = Promise.resolve();
    handlers[type]!({ waitUntil: (p: Promise<unknown>) => (work = p) });
    await work;
  };
  /** 가로채지 않으면 null */
  const request = async (r: Req) => {
    let answer: Promise<Response> | null = null;
    const work: Promise<unknown>[] = [];
    handlers.fetch!({ request: r, respondWith: (p: Promise<Response>) => (answer = p), waitUntil: (p: Promise<unknown>) => work.push(p) });
    const response = answer ? await (answer as Promise<Response>) : null;
    await Promise.all(work);
    return response;
  };
  return { install: () => lifecycle("install"), activate: () => lifecycle("activate"), request, claim };
}
const cached = () => [...stores.values()].flatMap((store) => [...store.keys()]).map((url) => url.replace(ORIGIN, ""));
const offline = () => network.mockRejectedValue(new TypeError("offline"));

beforeEach(() => {
  stores = new Map();
  network.mockReset();
  network.mockImplementation(async (input) => basic((typeof input === "string" ? input : input.url).endsWith("/offline") ? HTML : "ok"));
});

describe("서비스 워커", () => {
  it("설치: 오프라인 화면과 그 화면이 쓰는 파일만 저장한다", async () => {
    await start("1").install();
    expect(cached().sort()).toEqual(["/_next/static/chunks/b.js", "/_next/static/chunks/c.js", "/_next/static/css/a.css", "/offline"]);
  });

  it("오프라인 화면이나 파일 하나라도 받지 못하면 설치하지 않는다", async () => {
    network.mockResolvedValueOnce(basic("down", 503));
    await expect(start("1").install()).rejects.toThrow();
    network.mockResolvedValueOnce(basic(HTML)).mockResolvedValueOnce(basic("none", 404));
    await expect(start("1").install()).rejects.toThrow();
    expect(cached()).not.toContain("/offline");
  });

  it("오프라인 화면이 다른 곳으로 이동된 응답이면 설치하지 않는다", async () => {
    network.mockResolvedValueOnce(Object.defineProperty(basic(HTML), "redirected", { value: true }));
    await expect(start("1").install()).rejects.toThrow();
    expect(cached()).toEqual([]);
  });

  it("오프라인 화면은 쿠키 없이, 브라우저 캐시를 거치지 않고 받는다", async () => {
    await start("1").install();
    expect(network.mock.calls[0]).toEqual(["/offline", { cache: "no-store", credentials: "omit" }]);
  });

  it("관리자·API는 어떤 요청이든 가로채지 않는다", async () => {
    const sw = start("1");
    for (const path of ["/admin", "/admin/", "/admin/prices?x=1", "/api/v1/regions", "/api/v1/admin/me", "/api", "/%61dmin/prices", "//admin", "/ADMIN", "/%E0%A4%A"]) {
      const url = ORIGIN + path;
      expect(await sw.request(req("/", { url, mode: "navigate" })), path).toBeNull();
      expect(await sw.request(req("/", { url })), path).toBeNull();
    }
    expect(await sw.request(req("/_next/static/chunks/x.js", { referrer: `${ORIGIN}/admin/prices` }))).toBeNull();
    expect(network).not.toHaveBeenCalled();
    expect(cached()).toEqual([]);
  });

  it("다른 출처, GET이 아닌 요청, 화면 전환(RSC), 그 밖의 파일은 그대로 둔다", async () => {
    const sw = start("1");
    for (const r of [go("https://other.test/"), req("/search", { method: "POST", mode: "navigate" }), req("/products/a?_rsc=1"), req("/icons/icon-192.png"), req("/_next/image?url=a")]) {
      expect(await sw.request(r), r.url).toBeNull();
    }
    expect(await sw.request(go("/administrator"))).not.toBeNull(); // 이름만 비슷한 소비자 주소
  });

  it("화면 이동: 네트워크가 먼저고 저장하지 않는다. 4xx·5xx도 그대로 보인다", async () => {
    const sw = start("1");
    await sw.install();
    const before = cached();
    for (const status of [200, 404, 500, 503]) {
      network.mockResolvedValueOnce(basic("server", status));
      const response = await sw.request(go("/products/a"));
      expect([response!.status, await response!.text()]).toEqual([status, "server"]);
    }
    expect(cached()).toEqual(before);
  });

  it("화면 이동이 네트워크에서 실패하면 오프라인 화면, 그것도 없으면 실패 그대로", async () => {
    const sw = start("1");
    offline();
    await expect(sw.request(go("/"))).rejects.toThrow("offline");
    network.mockImplementation(async () => basic(HTML));
    await sw.install();
    offline();
    expect(await (await sw.request(go("/products/a?region=x")))!.text()).toBe(HTML);
  });

  it("정적 파일: 캐시 먼저, 없으면 받아서 저장. 실패한 응답은 저장하지 않는다", async () => {
    const sw = start("1");
    network.mockResolvedValueOnce(basic("none", 404));
    expect((await sw.request(req("/_next/static/chunks/x.js")))!.status).toBe(404);
    expect(cached()).toEqual([]);
    network.mockResolvedValueOnce(basic("일부", 206));
    expect((await sw.request(req("/_next/static/chunks/x.js")))!.status).toBe(206);
    network.mockResolvedValueOnce(new Response("다른 종류")); // type이 basic이 아님
    expect(await (await sw.request(req("/_next/static/chunks/x.js")))!.text()).toBe("다른 종류");
    expect(cached()).toEqual([]);
    await sw.request(req("/_next/static/chunks/x.js"));
    expect(cached()).toEqual(["/_next/static/chunks/x.js"]);
    offline();
    expect(await (await sw.request(req("/_next/static/chunks/x.js")))!.text()).toBe("ok");
  });

  it("새 배포: 설치만으로는 옛 캐시를 두고, 활성화할 때 우리 캐시의 옛 것만 지운다", async () => {
    await start("1").install();
    stores.set("other-cache", new Map());
    const next = start("2");
    await next.install();
    expect([...stores.keys()]).toEqual(["ddooby-static-1", "other-cache", "ddooby-static-2"]);
    await next.activate();
    expect([...stores.keys()]).toEqual(["other-cache", "ddooby-static-2"]);
    expect(next.claim).toHaveBeenCalled();
  });
});

it("비상용 워커: 바로 넘겨받아 우리 캐시와 등록만 지우고 요청은 맡지 않는다", async () => {
  const source = readFileSync(fileURLToPath(new URL("./off.js", import.meta.url)), "utf8");
  const handlers: Record<string, (event: object) => void> = {};
  const names = new Set(["ddooby-static-1", "ddooby-static-2", "other-cache"]);
  const skipWaiting = vi.fn();
  const unregister = vi.fn(async () => true);
  const self = { skipWaiting, registration: { unregister }, addEventListener: (type: string, handler: (event: object) => void) => (handlers[type] = handler) };
  runInNewContext(source, { self, caches: { keys: async () => [...names], delete: async (name: string) => names.delete(name) }, Promise });
  handlers.install!({});
  expect(skipWaiting).toHaveBeenCalled();
  let work: Promise<unknown> = Promise.resolve();
  handlers.activate!({ waitUntil: (p: Promise<unknown>) => (work = p) });
  await work;
  expect([...names]).toEqual(["other-cache"]);
  expect(unregister).toHaveBeenCalled();
  expect(handlers.fetch).toBeUndefined();
});
