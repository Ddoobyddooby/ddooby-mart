/**
 * `pnpm test:e2e`: 격리 Supabase + API + 운영 빌드 웹을 띄워 브라우저 테스트를 돌리고, 띄운 것만 정리한다.
 * 뒤에 붙인 인자는 Playwright에 넘긴다(예: `pnpm test:e2e -g 철회 --headed`).
 */
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { randomBytes } from "node:crypto";
import { createWriteStream, existsSync, mkdirSync, mkdtempSync, cpSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, dirname, join } from "node:path";
import { createInterface } from "node:readline";

import { freePortBase, isolatedConfig, portsFrom, PROJECT_PREFIX } from "./support/isolation.ts";
import { readSecrets, redact, rememberSecret } from "./support/redact.ts";
import { API_DIR, apiCommand, checkStack, cleanEnv, ROOT, run, sql, type Stack } from "./support/stack.ts";

const EXCLUDED = "realtime,imgproxy,mailpit,postgres-meta,studio,edge-runtime,logflare,vector,supavisor";
const WINDOWS = process.platform === "win32";
// .bin의 실행 파일은 Windows에서 바로 띄울 수 없어 Node로 연다
const SUPABASE = join(ROOT, "node_modules/supabase/dist/supabase.js");
const NEXT = join(ROOT, "apps/web/node_modules/next/dist/bin/next");
const PLAYWRIGHT = join(ROOT, "node_modules/@playwright/test/cli.js");
// 자식까지 한 번에 끝낼 수 있게 프로세스 묶음을 따로 만든다. Windows에는 묶음이 없고 taskkill이 자식을 찾아 끝낸다
const GROUP = { detached: !WINDOWS, windowsHide: true };
const LOG_TAIL = 40;
const SCREEN_LINES = 150;

const args = process.argv.slice(2);
if (args.some((arg) => /^--(trace|output|reporter)/.test(arg))) {
  console.error("trace·보고서 파일에는 비밀번호와 인증 앱 키가 그대로 남아 쓸 수 없습니다. 화면을 보려면 --headed나 --debug를 쓰세요.");
  process.exit(2);
}

const runDir = mkdtempSync(join(tmpdir(), "ddooby-e2e-")); // 0700
const secretsFile = join(runDir, "secrets");
writeFileSync(secretsFile, "", { mode: 0o600 });
const projectId = `${PROJECT_PREFIX}${randomBytes(4).toString("hex")}`;
const services = new Map<string, ChildProcess>();
const logs = new Set<string>();
let stackStarted = false;
let stopping: Promise<void> | null = null;

const say = (text: string) => console.log(redact(text, readSecrets(secretsFile)));

function secret(value: string): string {
  rememberSecret(secretsFile, value);
  if (process.env.GITHUB_ACTIONS) console.log(`::add-mask::${value}`);
  return value;
}

const newSecret = () => secret(randomBytes(24).toString("hex"));

async function step<T>(name: string, work: () => Promise<T>): Promise<T> {
  const started = Date.now();
  const result = await work();
  say(`✓ ${name} (${((Date.now() - started) / 1000).toFixed(1)}초)`);
  return result;
}

function logFile(name: string) {
  const file = join(runDir, `${name}.log`);
  logs.add(file);
  return createWriteStream(file, { flags: "a", mode: 0o600 });
}

async function logged(name: string, command: string, commandArgs: string[], options: Parameters<typeof run>[2]) {
  const log = logFile(name);
  try {
    return await run(command, commandArgs, { ...options, onOutput: (chunk) => log.write(chunk) });
  } finally {
    log.end();
  }
}

function serve(name: string, command: string, commandArgs: string[], cwd: string, env: NodeJS.ProcessEnv) {
  const log = logFile(name);
  const child = spawn(command, commandArgs, { cwd, env, ...GROUP, stdio: ["ignore", "pipe", "pipe"] });
  child.stdout.pipe(log, { end: false });
  child.stderr.pipe(log, { end: false });
  child.on("error", () => undefined);
  services.set(name, child);
}

async function waitFor(name: string, url: string) {
  const deadline = Date.now() + 60_000;
  while (Date.now() < deadline) {
    const child = services.get(name);
    if (!child?.pid || child.exitCode !== null || child.signalCode !== null) throw new Error(`${name} 서버가 켜지지 않았습니다`);
    const ok = await fetch(url, { redirect: "manual", signal: AbortSignal.timeout(5_000) }).then((r) => r.status === 200, () => false);
    if (ok) return;
    await new Promise((done) => setTimeout(done, 200));
  }
  throw new Error(`${name} 서버가 60초 안에 준비되지 않았습니다`);
}

async function startStack(): Promise<Stack> {
  const base = await freePortBase();
  const ports = portsFrom(base);
  const workdir = join(runDir, "supabase-project");
  mkdirSync(workdir);
  for (const name of ["migrations", "seed.sql"]) cpSync(join(ROOT, "supabase", name), join(workdir, "supabase", name), { recursive: true });
  writeFileSync(join(workdir, "supabase/config.jsonc"), isolatedConfig(readFileSync(join(ROOT, "supabase/config.jsonc"), "utf8"), projectId, base));

  await step("격리 Supabase", async () => {
    stackStarted = true;
    await logged("supabase", process.execPath, [SUPABASE, "start", "--workdir", workdir, "-x", EXCLUDED], {});
    logs.delete(join(runDir, "supabase.log")); // 켜졌으면 볼 것이 없고 키 목록만 들어 있다
  });
  const status = await run(process.execPath, [SUPABASE, "status", "--workdir", workdir, "-o", "env"]);
  const read = (name: string) => {
    const value = new RegExp(`^${name}="(.*)"$`, "m").exec(status)?.[1];
    if (!value) throw new Error(`supabase status에서 ${name}을 읽지 못했습니다`);
    return value;
  };
  const publishableKey = secret(read("PUBLISHABLE_KEY"));
  const stack = checkStack({
    projectId,
    webUrl: `http://127.0.0.1:${ports.web}`,
    apiUrl: `http://127.0.0.1:${ports.api}`,
    supabaseUrl: read("API_URL"),
    ownerDatabaseUrl: read("DB_URL"),
    secretKey: secret(read("SECRET_KEY")),
    publishableKey,
    dbContainer: `supabase_db_${projectId}`,
    runDir,
    secretsFile,
  });

  // API는 운영처럼 권한이 좁은 로그인 역할로 접속한다
  const apiPassword = newSecret();
  const internalKey = newSecret();
  const roleSql = await run("uv", apiCommand(["python", "-m", "app.cli.api_login_role", "--role", "ddooby_api_e2e", "--password-stdin"]), {
    cwd: runDir,
    env: cleanEnv({ PYTHONPATH: API_DIR }),
    input: `${apiPassword}\n`,
  });
  await sql(stack.dbContainer, roleSql);

  serve(
    "api",
    "uv",
    apiCommand(["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(ports.api)]),
    runDir,
    cleanEnv({
      PYTHONPATH: API_DIR,
      DATABASE_URL: `postgresql://ddooby_api_e2e:${apiPassword}@127.0.0.1:${ports.db}/postgres`,
      SUPABASE_URL: stack.supabaseUrl,
      SUPABASE_SECRET_KEY: stack.secretKey,
      SUPABASE_JWT_ISSUER: `${stack.supabaseUrl}/auth/v1`,
      SUPABASE_JWT_AUDIENCE: "authenticated",
      INTERNAL_API_KEY: internalKey,
      AI_PROVIDER: "mock",
      REFERENCE_PROVIDER: "mock",
    }),
  );
  // Next는 apps/web/.env.local도 읽는다. 여기서 정한 이름은 빈 값이라도 파일 값으로 바뀌지 않는다
  const webEnv = cleanEnv({
    NEXT_TELEMETRY_DISABLED: "1",
    NEXT_PUBLIC_SUPABASE_URL: stack.supabaseUrl,
    NEXT_PUBLIC_DEFAULT_REGION_CODE: "",
    SUPABASE_PUBLISHABLE_KEY: publishableKey,
    API_BASE_URL: stack.apiUrl,
    INTERNAL_API_KEY: internalKey,
    CLIENT_IP_HEADER: "",
  });
  const webDir = join(ROOT, "apps/web");
  await step("웹 운영 빌드", () => logged("web-build", process.execPath, [NEXT, "build"], { cwd: webDir, env: webEnv }));
  logs.delete(join(runDir, "web-build.log")); // 성공했으면 볼 것이 없다
  serve("web", process.execPath, [NEXT, "start", "--hostname", "127.0.0.1", "--port", String(ports.web)], webDir, webEnv);
  await step("API·웹 준비", async () => {
    await waitFor("api", `${stack.apiUrl}/health/ready`);
    await waitFor("web", `${stack.webUrl}/admin/login`);
  });
  return stack;
}

async function test(stack: Stack): Promise<number> {
  const stackFile = join(runDir, "stack.json");
  writeFileSync(stackFile, JSON.stringify(stack), { mode: 0o600 });
  const child = spawn(process.execPath, [PLAYWRIGHT, "test", "--config", join(ROOT, "tests/e2e/playwright.config.ts"), ...args], {
    cwd: ROOT,
    env: cleanEnv({ NODE_ENV: "test", E2E_STACK_FILE: stackFile, FORCE_COLOR: "0" }),
    ...GROUP,
    stdio: ["inherit", "pipe", "pipe"],
  });
  services.set("playwright", child);
  for (const stream of [child.stdout, child.stderr]) createInterface({ input: stream }).on("line", (line) => {
      if (!line.trimStart().startsWith("Error Context:")) say(line); // 곧 지울 파일의 주소. 내용은 showScreens가 보여 준다
    });
  return new Promise((done, fail) => {
    child.on("error", fail);
    child.on("close", (code) => done(code ?? 1));
  });
}

/** 실패한 순간의 화면을 글자로 보여 준다. 입력칸의 값도 들어 있어 반드시 가려서만 내보낸다. */
function showScreens() {
  const output = join(runDir, "playwright");
  if (!existsSync(output)) return;
  const secrets = readSecrets(secretsFile);
  for (const entry of readdirSync(output, { recursive: true, encoding: "utf8" })) {
    if (basename(entry) !== "error-context.md") continue;
    const text = readFileSync(join(output, entry), "utf8");
    const screen = [...text.matchAll(/^```yaml\n([\s\S]*?)^```/gm)].map((block) => block[1]).join("\n").trim();
    if (!screen) continue;
    console.log(`\n── 실패한 순간의 화면: ${dirname(entry)} (비밀값 가림)`);
    console.log(redact(screen, secrets).split("\n").slice(0, SCREEN_LINES).join("\n"));
  }
}

function showLogs() {
  const secrets = readSecrets(secretsFile);
  for (const file of logs) {
    if (!existsSync(file)) continue;
    const lines = readFileSync(file, "utf8")
      .trimEnd()
      .split("\n")
      .filter((line) => !/key|secret|jwt|token|password/i.test(line)) // CI api-db 잡과 같은 규칙
      .slice(-LOG_TAIL);
    console.log(`\n── ${file.slice(runDir.length + 1)} (마지막 ${lines.length}줄, 비밀값 가림)`);
    console.log(redact(lines.join("\n"), secrets));
  }
}

async function stopService(child: ChildProcess) {
  if (!child.pid || child.exitCode !== null || child.signalCode !== null) return;
  const closed = new Promise((done) => child.once("exit", done));
  const kill = (signal: NodeJS.Signals) => {
    if (WINDOWS) {
      spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore", windowsHide: true });
      return;
    }
    try {
      process.kill(-child.pid!, signal);
    } catch {
      // 이미 끝났다
    }
  };
  kill("SIGTERM");
  const timer = setTimeout(() => kill("SIGKILL"), 10_000);
  await closed;
  clearTimeout(timer);
}

/** 이 실행이 띄운 프로세스와 이 실행의 Supabase 프로젝트만 지운다. */
function stop(): Promise<void> {
  stopping ??= (async () => {
    await Promise.all([...services.values()].map(stopService));
    if (stackStarted) {
      await run(process.execPath, [SUPABASE, "stop", "--project-id", projectId, "--no-backup"]).catch(() => {
        console.error(`Supabase를 정리하지 못했습니다. 직접 지워 주세요: pnpm exec supabase stop --project-id ${projectId} --no-backup`);
        process.exitCode = 1;
      });
    }
    rmSync(runDir, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 }); // Windows는 막 끝난 프로세스의 파일을 잠시 잡고 있다
  })();
  return stopping;
}

for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"] as const) {
  process.on(signal, () => {
    if (!stopping) console.log("브라우저 테스트 중단: 띄운 것을 정리합니다");
    void stop().finally(() => process.exit(130));
  });
}

let code = 1;
try {
  const stack = await startStack();
  const started = Date.now();
  code = await test(stack);
  if (!stopping) say(`브라우저 테스트 ${code === 0 ? "통과" : "실패"} (${((Date.now() - started) / 1000).toFixed(1)}초)`);
} catch (error) {
  if (!stopping) say(`E2E 중단: ${error instanceof Error ? error.message : "알 수 없는 오류"}`);
}
if (!stopping) {
  if (code !== 0) {
    showScreens();
    showLogs();
  }
  await stop();
  console.log("✓ 정리(이 실행이 띄운 서버와 Supabase만)");
  process.exit(Number(process.exitCode) || code);
}
