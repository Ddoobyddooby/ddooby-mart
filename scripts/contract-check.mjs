// pnpm contract:check의 마지막 단계(T10). api:generate가 만든 결과가 커밋(HEAD)과 같은지 본다.
// 작업 트리·인덱스를 각각 HEAD와 비교하므로 스테이징만 한 생성물·오래된 생성물도 실패한다(T10 리뷰 S2-3).
// 커밋하기 전에는 실패하는 게 정상이다: 생성 결과를 커밋한 뒤 다시 확인한다.
import { spawnSync } from "node:child_process";

const target = "packages/api-client";
const git = (args) => spawnSync("git", args, { stdio: ["ignore", "pipe", "inherit"], encoding: "utf8" });

// 작업 트리 ↔ HEAD: 재생성 결과가 커밋과 다른가
const diff = git(["diff", "--exit-code", "--stat", "HEAD", "--", target]);
// 인덱스 ↔ HEAD: 오래된 생성물이 스테이징돼 있으면 작업 트리가 맞아도 그대로 커밋될 수 있다
const staged = git(["diff", "--cached", "--exit-code", "--stat", "HEAD", "--", target]);
const untracked = git(["ls-files", "--others", "--exclude-standard", "--", target]);
const failed = (r) => r.status === null || r.status > 1;
if (failed(diff) || failed(staged) || untracked.status !== 0) {
  console.error("contract:check: git 실행 실패");
  process.exit(2);
}

const changed = diff.status === 1;
const stagedChanged = staged.status === 1;
const added = untracked.stdout.trim();
if (!changed && !stagedChanged && !added) {
  console.log("contract:check: OpenAPI 스냅숏·생성 타입이 커밋(HEAD)과 같다");
  process.exit(0);
}

console.error("\ncontract:check 실패: 재생성 결과가 커밋(HEAD)과 다릅니다 — pnpm api:generate 결과를 커밋하세요.");
if (changed) console.error(`작업 트리(재생성 결과)와 HEAD의 차이:\n${diff.stdout}`);
if (stagedChanged) console.error(`스테이징된 내용과 HEAD의 차이(커밋하면 이대로 들어간다):\n${staged.stdout}`);
if (added) console.error(`커밋되지 않은 새 파일:\n${added}\n`);
console.error(
  [
    "고치는 법:",
    "  1. 이 검사가 이미 `pnpm api:generate`를 실행해 작업 트리에 새 결과를 만들어 두었다",
    "  2. `git diff HEAD -- packages/api-client`로 바뀐 계약을 검토한다 — 호환성 판정은 docs/api/contract.md 7.1절",
    "  3. openapi.json·src/schema.ts를 API 변경과 같은 커밋에 넣고 다시 확인한다(커밋 전에는 실패하는 게 정상)",
  ].join("\n"),
);
process.exit(1);
