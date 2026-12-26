/**
 * 비상용: 이미 설치된 서비스 워커를 없앤다. 쓰는 법은 docs/DEVELOPMENT.md "잘못된 서비스 워커 되돌리기".
 * fetch를 맡지 않으므로 넘겨받는 순간부터 모든 요청이 네트워크로 간다. 저장한 가격(IndexedDB)은 건드리지 않는다.
 */
self.addEventListener("install", () => self.skipWaiting()); // 열린 탭이 닫히기를 기다리지 않는다
self.addEventListener("activate", (event) =>
  event.waitUntil(
    (async () => {
      const names = await caches.keys();
      await Promise.all(names.filter((name) => name.startsWith("ddooby-static-")).map((name) => caches.delete(name)));
      await self.registration.unregister();
    })(),
  ),
);
