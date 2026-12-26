import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";

/** 빌드할 때 한 번만 만든다. BUILD_ID가 달라져야 브라우저가 새 배포를 알아보고 옛 캐시를 지운다. */
export const dynamic = "force-static";

export function GET() {
  const source = readFileSync(join(process.cwd(), "src/sw/sw.js"), "utf8").replace("__BUILD_ID__", randomUUID());
  return new Response(source, { headers: { "content-type": "text/javascript; charset=utf-8", "cache-control": "no-cache" } });
}
