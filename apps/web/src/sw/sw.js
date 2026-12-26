/**
 * 서비스 워커(T29). app/sw.js/route.ts가 빌드마다 다른 BUILD_ID를 넣어 /sw.js로 내보낸다. 테스트는 sw.test.ts.
 *
 * - 저장하는 것은 오프라인 화면 하나와 /_next/static 파일뿐이다. API 응답과 관리자 화면은 가로채지도 저장하지도 않는다.
 *   가격은 화면이 검사한 뒤 IndexedDB에 따로 둔다(lib/offline/store.ts).
 * - skipWaiting을 부르지 않는다. 옛 화면이 열려 있는 동안 옛 캐시를 지우면 그 화면이 나중에 부르는 파일이 사라진다.
 *   화면 이동은 늘 네트워크라서 기다리는 동안에도 새 배포의 화면이 보인다.
 */
const BUILD_ID = "__BUILD_ID__";
const PREFIX = "ddooby-static-";
const CACHE = PREFIX + BUILD_ID;
const OFFLINE_URL = "/offline";
const ASSETS = "/_next/static/";

/** 서버가 같은 경로로 읽을 수 있는 표기(%61dmin, //admin)까지 풀어 본다. 풀 수 없으면 null */
function plainPath(pathname) {
  try {
    return decodeURIComponent(pathname).replace(/[\\/]+/g, "/");
  } catch {
    return null;
  }
}

function isPrivate(pathname) {
  const path = plainPath(pathname);
  return path === null || /^\/(admin|api)(\/|$)/i.test(path);
}

/** "page": 네트워크, 실패하면 오프라인 화면. "asset": 캐시 먼저. null: 손대지 않는다 */
function routeOf({ method, mode, url, referrer }) {
  const { origin, pathname } = new URL(url);
  if (method !== "GET" || origin !== self.location.origin || isPrivate(pathname)) return null;
  if (mode === "navigate") return "page";
  if (!pathname.startsWith(ASSETS)) return null; // 화면 전환(RSC)도 여기다. 실패하면 Next가 일반 이동으로 바꾼다
  // 관리자 화면이 부른 파일도 건드리지 않는다
  return referrer && URL.canParse(referrer) && isPrivate(new URL(referrer).pathname) ? null : "asset";
}

/** 오프라인 화면의 HTML이 쓰는 정적 파일 주소 */
function assetsIn(html) {
  return [...new Set(html.match(/\/_next\/static\/[^"'\\\s<>)]+/g) ?? [])];
}

async function install() {
  const page = await fetch(OFFLINE_URL, { cache: "no-store", credentials: "omit" });
  if (!page.ok || page.redirected) throw new Error("offline page");
  const assets = assetsIn(await page.clone().text());
  const cache = await caches.open(CACHE);
  await cache.addAll(assets); // 하나라도 받지 못하면 설치하지 않고 다음 방문에 다시 한다
  await cache.put(OFFLINE_URL, page);
}

async function activate() {
  const names = await caches.keys();
  await Promise.all(names.filter((name) => name.startsWith(PREFIX) && name !== CACHE).map((name) => caches.delete(name)));
  await self.clients.claim();
}

async function openPage(request) {
  try {
    return await fetch(request); // 4xx·5xx도 서버의 답이므로 그대로 보인다
  } catch (error) {
    const page = await (await caches.open(CACHE)).match(OFFLINE_URL, { ignoreVary: true });
    if (page) return page;
    throw error;
  }
}

async function openAsset(event) {
  const cache = await caches.open(CACHE).catch(() => null);
  const saved = await cache?.match(event.request, { ignoreVary: true });
  if (saved) return saved;
  const response = await fetch(event.request);
  if (cache && response.status === 200 && response.type === "basic") {
    event.waitUntil(cache.put(event.request, response.clone()).catch(() => undefined)); // 저장 공간 부족
  }
  return response;
}

self.addEventListener("install", (event) => event.waitUntil(install()));
self.addEventListener("activate", (event) => event.waitUntil(activate()));
self.addEventListener("fetch", (event) => {
  const route = routeOf(event.request);
  if (route === "page") event.respondWith(openPage(event.request));
  else if (route === "asset") event.respondWith(openAsset(event));
});
