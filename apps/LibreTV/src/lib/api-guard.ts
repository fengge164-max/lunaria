import { NextResponse } from 'next/server';
import { gateFailureStatus } from './tv-gate';

/** The gateway verifies the site session. Next only trusts its private proof. */
export function guardRequest(req: Pick<Request, 'headers'>): NextResponse | null {
  const status = gateFailureStatus(req.headers);
  if (status === null) return null;
  return NextResponse.json(
    { error: status === 401 ? '未登录' : '访问验证暂不可用' },
    { status, headers: { 'Cache-Control': 'private, no-store' } }
  );
}

export function jsonError(message: string, status: number): NextResponse {
  return NextResponse.json({ error: message }, { status });
}
