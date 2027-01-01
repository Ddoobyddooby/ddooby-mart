import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";

import { assertIsolated, assertProject, freePortBase, isolatedConfig, portsFrom } from "../support/isolation.ts";
import { redact } from "../support/redact.ts";
import { cleanEnv, ROOT, run } from "../support/stack.ts";
import { freshCode, totpAt, wrongCode } from "../support/totp.ts";

const RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"; // RFC 6238 부록 B의 "12345678901234567890"
const PROJECT = "ddooby-mart-e2e-0a1b2c3d";

test("공유 DB·기존 포트·다른 컴퓨터의 주소를 거부한다", () => {
  for (const address of [
    "postgresql://postgres:postgres@127.0.0.1:54322/postgres",
    "http://127.0.0.1:54321",
    "http://127.0.0.1:3001",
    "http://127.0.0.1:8000",
    "http://127.0.0.1",
    "http://localhost:20001",
    "https://example.supabase.co:20001",
    "주소 아님",
  ]) {
    assert.throws(() => assertIsolated("검사", address), /중단합니다/, address);
  }
  assert.doesNotThrow(() => assertIsolated("검사", "postgresql://u:p@127.0.0.1:20002/postgres"));
  assert.throws(() => assertIsolated("검사", "postgresql://u:hunter2@127.0.0.1:54322/postgres"), (error: Error) => !error.message.includes("hunter2"));
});

test("공유 프로젝트 이름을 거부한다", () => {
  for (const id of ["ddooby-mart", "ddooby-mart-audit", "ddooby-mart-e2e-", "ddooby-mart-e2e-xyz", "0a1b2c3d"]) assert.throws(() => assertProject(id), /중단합니다/, id);
  assert.doesNotThrow(() => assertProject(PROJECT));
});

test("저장소의 Supabase 설정에서 공유 포트와 이름이 남지 않는다", async () => {
  const base = await freePortBase();
  const source = readFileSync(new URL("../../../supabase/config.jsonc", import.meta.url), "utf8");
  const config = isolatedConfig(source, PROJECT, base);
  assert.doesNotMatch(config, /5432\d/);
  assert.doesNotMatch(config, /"project_id": "ddooby-mart"/);
  assert.match(config, new RegExp(`"port": ${portsFrom(base).db}\\b`));
});

test("자식 프로세스에 PATH는 넘기고 셸의 DB 주소와 키는 넘기지 않는다", () => {
  const secrets = { DATABASE_URL: "a", SUPABASE_SECRET_KEY: "b", OPENAI_API_KEY: "c" };
  const before = { ...process.env };
  Object.assign(process.env, secrets);
  try {
    const env = cleanEnv();
    assert.ok(Object.keys(env).some((name) => name.toUpperCase() === "PATH")); // Windows에서는 Path다
    for (const name of Object.keys(secrets)) assert.equal(name in env, false, name);
  } finally {
    for (const name of Object.keys(secrets)) {
      if (before[name] === undefined) delete process.env[name];
      else process.env[name] = before[name];
    }
  }
});

test("명령이 실패하면 이름과 하위 명령만 알리고 경로와 나머지 인자는 넣지 않는다", async () => {
  await assert.rejects(run(process.execPath, [join(ROOT, "없는폴더/supabase.js"), "status", "--key", "hunter2"]), { message: "supabase.js status 실패(종료 코드 1)" });
});

test("TOTP가 RFC 6238 예시와 같다", () => {
  assert.equal(totpAt(RFC_SECRET, 59_000), "287082");
  assert.equal(totpAt(RFC_SECRET, 1_111_111_109_000), "081804");
  assert.equal(totpAt(RFC_SECRET, 20_000_000_000_000), "353130");
});

test("같은 숫자를 다시 내지 않고, 다음 구간의 숫자는 지금 구간이 2초 지난 뒤에만 낸다", async () => {
  const start = 1_800_000_000_000;
  let time = start;
  const now = () => time;
  /** notYet까지는 기다리고 ready에는 낸다 */
  const waits = async (notYet: number, ready: number) => {
    let done = false;
    const code = freshCode(RFC_SECRET, now).finally(() => (done = true));
    time = start + notYet;
    await new Promise((next) => setTimeout(next, 250));
    assert.equal(done, false, `${notYet}ms`);
    time = start + ready;
    return code;
  };
  assert.equal(await freshCode(RFC_SECRET, now), totpAt(RFC_SECRET, start)); // 지금 구간은 시작 직후에도 바로
  assert.equal(await waits(1_999, 2_000), totpAt(RFC_SECRET, start + 30_000));
  assert.equal(await waits(31_999, 32_000), totpAt(RFC_SECRET, start + 60_000)); // 두 칸 앞서지 않는다
  time = start + 95_000;
  assert.equal(await freshCode(RFC_SECRET, now), totpAt(RFC_SECRET, start + 90_000)); // 새 구간이면 다시 바로
});

test("틀린 숫자는 30초 경계를 지나도 틀리다", () => {
  const time = 1_800_000_029_999;
  const code = wrongCode(RFC_SECRET, time);
  for (let step = -10; step <= 10; step++) assert.notEqual(totpAt(RFC_SECRET, time + step * 30_000), code);
});

test("출력에서 비밀값을 가린다", () => {
  const password = "pw.A+b(c)-1234567890";
  const line = `fill("${password}") 잘림 pw.A+b(c)-12… 키 GEZD GNBV GY3T QOJQ GEZD GNBV GY3T QOJQ ${RFC_SECRET} <img src="data:image/svg+xml;base64,AAAA"> eyJhbGciOi.eyJzdWIi.sig sb_secret_abc postgresql://u:p@h/db 숫자 287082`;
  const out = redact(line, [password, "287082"]);
  assert.doesNotMatch(out, /pw\.A|GEZD|QOJQ|AAAA|eyJ|sb_secret|u:p|287082/);
  assert.match(out, /^fill\("\[가림\]"\) 잘림/);
  assert.equal(redact("상품 4,580원 expect(locator).toBeVisible()", []), "상품 4,580원 expect(locator).toBeVisible()");
});
