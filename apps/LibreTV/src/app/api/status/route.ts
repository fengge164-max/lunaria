import { NextResponse } from 'next/server';
import { guardRequest } from '@/lib/api-guard';
import { getEnvSources } from '@/lib/env-sources';
import { getEnvLiveSources } from '@/lib/env-live-sources';
import { getEnvSubscriptions } from '@/lib/env-subscriptions';
import { getEnvRecommendSource } from '@/lib/env-recommend-source';
import { getEnvImageMode } from '@/lib/env-image-mode';

export const runtime = 'nodejs';

export async function GET(req: Request) {
  const guarded = guardRequest(req);
  if (guarded) return guarded;
  return NextResponse.json({
    verified: true,
    version: process.env.APP_VERSION || 'dev',
    defaultSources: getEnvSources(),
    defaultLiveSources: getEnvLiveSources(),
    defaultSubscriptions: getEnvSubscriptions(),
    defaultRecommendSource: getEnvRecommendSource() ?? null,
    defaultImageMode: getEnvImageMode() ?? null,
  }, { headers: { 'Cache-Control': 'private, no-store' } });
}
