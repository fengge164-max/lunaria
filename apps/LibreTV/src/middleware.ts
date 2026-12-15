import { NextResponse, type NextRequest } from 'next/server';
import { guardRequest } from '@/lib/api-guard';

export function middleware(req: NextRequest) {
  if (req.nextUrl.pathname === '/api/lunaria-health' && (req.method === 'GET' || req.method === 'HEAD')) {
    return NextResponse.next();
  }
  return guardRequest(req) ?? NextResponse.next();
}

// Next applies its basePath to the matcher automatically.
export const config = { runtime: 'nodejs', matcher: ['/:path*'] };
