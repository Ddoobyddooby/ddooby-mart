/** 실행기가 띄운 격리 스택의 정보. 실행기가 임시 폴더에 쓰고 테스트가 읽는다. */
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { basename, join, resolve } from "node:path";

import { assertIsolated, assertProject, DB_CONTAINER_PREFIX } from "./isolation.ts";

export const ROOT = resolve(import.meta.dirname, "../../..");
export const API_DIR = join(ROOT, "apps/api");

export type Stack = {
  projectId: string;
  webUrl: string;
  apiUrl: string;
  supabaseUrl: string;
  /** 표 소유자 연결. 관리자 생성 명령에만 쓴다 */
  ownerDatabaseUrl: string;
  secretKey: string;
  /** 브라우저에 나가도 되는 키. 이 키만 가진 사람에게 무엇이 막히는지 볼 때 쓴다 */
  publishableKey: string;
  dbContainer: string;
  runDir: string;
  secretsFile: string;
};

export function checkStack(stack: Stack): Stack {
  assertProject(stack.projectId);
  if (stack.dbContainer !== `supabase_db_${stack.projectId}` || !stack.dbContainer.startsWith(DB_CONTAINER_PREFIX)) throw new Error("E2E 전용 DB가 아니라 중단합니다");
  assertIsolated("웹", stack.webUrl);
  assertIsolated("API", stack.apiUrl);
  assertIsolated("Supabase", stack.supabaseUrl);
  assertIsolated("DB", stack.ownerDatabaseUrl);
  return stack;
}

export function loadStack(): Stack {
  const file = process.env.E2E_STACK_FILE;
  if (!file) throw new Error("격리 스택 없이 실행할 수 없습니다. 저장소 루트에서 `pnpm test:e2e`로 실행해 주세요");
  return checkStack(JSON.parse(readFileSync(file, "utf8")) as Stack);
}

/**
 * 자식 프로세스에 넘길 환경변수. 셸에 있는 값은 실행에 필요한 것만 고른다.
 * DATABASE_URL이나 SUPABASE_* 같은 값이 셸에 있어도 이어받지 않는다.
 */
export function cleanEnv(extra: Record<string, string> = {}): NodeJS.ProcessEnv {
  const allowed = /^(PATH|HOME|USER|LOGNAME|SHELL|TMPDIR|LANG|LC_\w+|TERM|CI|GITHUB_ACTIONS|DOCKER_\w+|XDG_\w+|UV_\w+|PNPM_HOME|COREPACK_\w+|PLAYWRIGHT_BROWSERS_PATH|DISPLAY|WAYLAND_DISPLAY|SSL_CERT_FILE|NODE_EXTRA_CA_CERTS)$/;
  // Windows는 이름의 대소문자를 가리지 않고(Path), 사용자·임시 폴더의 이름이 다르다
  const windows = /^(PATH|PATHEXT|SYSTEMROOT|SYSTEMDRIVE|WINDIR|COMSPEC|USERPROFILE|APPDATA|LOCALAPPDATA|PROGRAMDATA|PROGRAMFILES|TEMP|TMP)$/i;
  const env = Object.fromEntries(Object.entries(process.env).filter(([name]) => allowed.test(name) || (process.platform === "win32" && windows.test(name))));
  return { ...env, NODE_ENV: "production", ...extra } as NodeJS.ProcessEnv;
}

/** 명령을 끝까지 실행하고 표준 출력을 돌려준다. 실패하면 이름과 하위 명령만 알리고 입력, 출력, 경로, 나머지 인자는 넣지 않는다. */
export function run(command: string, args: string[], options: { env?: NodeJS.ProcessEnv; cwd?: string; input?: string; onOutput?: (chunk: string) => void } = {}): Promise<string> {
  const [name = "", subcommand = ""] = command === process.execPath ? args : [command, ...args]; // Node로 연 것은 스크립트 이름으로 부른다
  return new Promise((done, fail) => {
    const child = spawn(command, args, { cwd: options.cwd ?? ROOT, env: options.env ?? cleanEnv(), stdio: "pipe" });
    let out = "";
    child.stdout.setEncoding("utf8").on("data", (chunk: string) => {
      out += chunk;
      options.onOutput?.(chunk);
    });
    child.stderr.setEncoding("utf8").on("data", (chunk: string) => options.onOutput?.(chunk));
    child.on("error", fail);
    child.on("close", (code) => (code === 0 ? done(out) : fail(new Error(`${basename(name)} ${subcommand} 실패(종료 코드 ${code})`))));
    child.stdin.on("error", () => undefined).end(options.input ?? "");
  });
}

/** API 폴더의 명령. 임시 폴더에서 돌려 apps/api/.env(공유 DB 주소가 있다)를 읽지 않게 한다. */
export const apiCommand = (args: string[]) => ["run", "--project", API_DIR, "--locked", ...args];

export function sql(dbContainer: string, input: string, variables: Record<string, string> = {}): Promise<string> {
  if (!dbContainer.startsWith(DB_CONTAINER_PREFIX)) throw new Error("E2E 전용 DB가 아니라 중단합니다");
  const vars = Object.entries(variables).flatMap(([name, value]) => ["-v", `${name}=${value}`]);
  return run("docker", ["exec", "-i", dbContainer, "psql", "-U", "postgres", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-qAt", ...vars], { input });
}
