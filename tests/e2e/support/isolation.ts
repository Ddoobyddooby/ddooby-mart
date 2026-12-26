/** 공유 DB(54322)와 이미 떠 있는 서버에 붙지 않게 막는 규칙. 실행기와 테스트 도우미가 같은 검사를 쓴다. */
import { randomInt } from "node:crypto";
import { createServer } from "node:net";

export const PROJECT_PREFIX = "ddooby-mart-e2e-";
export const DB_CONTAINER_PREFIX = `supabase_db_${PROJECT_PREFIX}`;

/** 이 범위 밖의 포트는 쓰지 않는다. 공유 Supabase(5432x)·개발 서버·OS 임시 포트(32768~)와 겹치지 않는다. */
const PORT_MIN = 20_000;
const PORT_MAX = 29_999;
const BLOCK = 20;

/** 실행 하나가 쓰는 포트 묶음. Supabase 설정의 5432N은 base+N이 된다. */
export function portsFrom(base: number) {
  return { supabase: base + 1, db: base + 2, api: base + 10, web: base + 11 };
}

/** 주소가 이 실행의 것이 아니면 던진다. 메시지에 주소를 넣지 않는다(연결 문자열에 비밀번호가 있다). */
export function assertIsolated(name: string, address: string): void {
  let url: URL;
  try {
    url = new URL(address);
  } catch {
    throw new Error(`${name}: 주소를 읽을 수 없어 중단합니다`);
  }
  const port = Number(url.port);
  if (url.hostname !== "127.0.0.1") throw new Error(`${name}: 이 컴퓨터(127.0.0.1)의 주소가 아니라 중단합니다`);
  if (!(port >= PORT_MIN && port <= PORT_MAX)) throw new Error(`${name}: E2E 전용 포트(${PORT_MIN}~${PORT_MAX})가 아니라 중단합니다`);
}

export function assertProject(projectId: string): void {
  if (!/^[0-9a-f]{8}$/.test(projectId.replace(PROJECT_PREFIX, "")) || !projectId.startsWith(PROJECT_PREFIX)) {
    throw new Error("E2E 전용 Supabase 프로젝트가 아니라 중단합니다");
  }
}

/** 격리 스택용 Supabase 설정. 프로젝트 이름과 포트만 바꾸고 나머지(인증 규칙 등)는 저장소 설정 그대로다. */
export function isolatedConfig(source: string, projectId: string, base: number): string {
  assertProject(projectId);
  const config = source.replace(/"project_id": "ddooby-mart"/, `"project_id": "${projectId}"`).replace(/\b5432(\d)\b/g, (_, digit: string) => String(base + Number(digit)));
  if (!config.includes(`"project_id": "${projectId}"`)) throw new Error("supabase/config.jsonc의 project_id를 바꾸지 못했습니다");
  return config;
}

function isFree(port: number): Promise<boolean> {
  return new Promise((resolve) => {
    const server = createServer();
    server.once("error", () => resolve(false));
    // Supabase는 모든 주소에 열리므로 모든 주소로 확인한다
    server.listen(port, () => server.close(() => resolve(true)));
  });
}

export async function freePortBase(): Promise<number> {
  for (let attempt = 0; attempt < 50; attempt++) {
    const base = PORT_MIN + BLOCK * randomInt((PORT_MAX + 1 - PORT_MIN) / BLOCK);
    const free = await Promise.all(Array.from({ length: BLOCK }, (_, offset) => isFree(base + offset)));
    if (free.every(Boolean)) return base;
  }
  throw new Error("비어 있는 포트를 찾지 못했습니다");
}
