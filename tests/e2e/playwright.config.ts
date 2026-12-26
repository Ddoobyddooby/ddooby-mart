import { join } from "node:path";

import { defineConfig, devices } from "@playwright/test";

import { loadStack } from "./support/stack.ts";

const stack = loadStack();

export default defineConfig({
  testDir: ".",
  testMatch: "*.spec.ts",
  outputDir: join(stack.runDir, "playwright"),
  // 로그인 시도 한도(IP 전체 15분 20번)를 함께 쓰므로 하나씩 돌린다
  workers: 1,
  // 흔들림을 숨기지 않는다
  retries: 0,
  forbidOnly: Boolean(process.env.CI),
  timeout: 90_000,
  expect: { timeout: 10_000 },
  reporter: "list",
  use: {
    ...devices["Desktop Chrome"],
    baseURL: stack.webUrl,
    locale: "ko-KR",
    timezoneId: "Asia/Seoul",
    actionTimeout: 10_000,
    navigationTimeout: 20_000,
    // 비밀번호·인증 앱 키·세션이 그대로 담겨 가릴 수 없다. 실패 원인은 가린 글자 출력으로 본다
    trace: "off",
    screenshot: "off",
    video: "off",
  },
});
