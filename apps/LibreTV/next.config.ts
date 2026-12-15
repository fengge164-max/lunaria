import type { NextConfig } from 'next';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { PHASE_DEVELOPMENT_SERVER, PHASE_PRODUCTION_SERVER } from 'next/constants';

// Next's transpiled config uses a synthetic module for programmatic starts.
const { assertGateConfigured } = createRequire(path.join(__dirname, 'next.config.ts'))('./src/lib/tv-gate-key.cjs');

/** 版本号以 package.json 为单一来源，构建时注入 process.env.APP_VERSION（/api/status 使用） */
function readAppVersion(): string {
  try {
    const pkg = JSON.parse(fs.readFileSync(path.join(process.cwd(), 'package.json'), 'utf8')) as {
      version?: string;
    };
    return pkg.version || '0.0.0';
  } catch {
    return '0.0.0';
  }
}

const nextConfig: NextConfig = {
  basePath: '/tv',
  // The mounted build must not start an older, password-based .next artifact by default.
  distDir: process.env.LUNARIA_TV_DIST || (process.env.DOCKER_BUILD === '1' ? '.next' : '.next-lunaria-site'),
  output: process.env.DOCKER_BUILD === '1' ? 'standalone' : undefined,
  reactStrictMode: true,
  env: { APP_VERSION: readAppVersion() },
  // 采集站/豆瓣等上游地址在运行时由用户配置，构建期无法枚举，关闭图片优化改用 <img>
  images: { unoptimized: true },
};

export default function configForPhase(phase: string): NextConfig {
  if (phase === PHASE_DEVELOPMENT_SERVER || phase === PHASE_PRODUCTION_SERVER) {
    assertGateConfigured();
  }
  return nextConfig;
}
