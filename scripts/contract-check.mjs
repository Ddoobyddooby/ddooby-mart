// pnpm contract:check의 마지막 단계(T10). api:generate가 만든 결과가 커밋된 것과 같은지 본다.
// 차이(수정·새 파일)가 있으면 실패하고 다시 실행할 명령을 알려 준다.
import { spawnSync } from "node:child_process";

const target = "packages/api-client";
const git = (args) => spawnSync("git", args, { stdio: ["ignore", "pipe", "inherit"], encoding: "utf8" });

const diff = git(["diff", "--exit-code", "--stat", "--", target]);
const untracked = git(["ls-files", "--others", "--exclude-standard", "--", target]);
if (diff.status === null || diff.status > 1 || untracked.status !== 0) {
  console.error("contract:check: git 실행 실패");
  process.exit(2);
}

const changed = diff.status === 1;
const added = untracked.stdout.trim();
if (!changed && !added) {
  console.log("contract:check: OpenAPI 스냅숏·생성 타입이 커밋된 것과 같다");
  process.exit(0);
}

console.error("\ncontract:check 실패: API 코드와 커밋된 계약(packages/api-client)이 다르다.");
if (changed) console.error(diff.stdout);
if (added) console.error(`커밋되지 않은 새 파일:\n${added}\n`);
console.error(
  [
    "고치는 법:",
    "  1. 루트에서 `pnpm api:generate`를 실행한다(이 검사가 이미 실행해 작업 트리에 반영돼 있다)",
    "  2. `git diff packages/api-client`로 바뀐 계약을 검토한다 — 의도한 변경인지, 공개한 code·필드를 깨지 않는지(docs/api/contract.md)",
    "  3. openapi.json·src/schema.ts를 API 변경과 같은 커밋에 넣는다",
  ].join("\n"),
);
process.exit(1);
