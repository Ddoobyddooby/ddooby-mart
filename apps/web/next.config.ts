import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  devIndicators: false,
  // next dev가 apps/web/AGENTS.md를 자동 생성·수정하지 않게 한다. 에이전트 지침은 루트 AGENTS.md·CLAUDE.md가 기준.
  agentRules: false,
  experimental: {
    agentUpgrade: false,
  },
};

export default nextConfig;
