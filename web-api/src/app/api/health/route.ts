import { NextResponse } from 'next/server';
import { pingDatabase } from '@/lib/supabase-admin';

export const dynamic = 'force-dynamic';

export async function GET() {
  const headers = { 'Cache-Control': 'no-store' };
  try {
    const ok = await pingDatabase();
    if (!ok) {
      return NextResponse.json({ status: 'unavailable', db: 'error' }, { status: 503, headers });
    }
    return NextResponse.json({ status: 'ok', db: 'ok' }, { status: 200, headers });
  } catch {
    return NextResponse.json({ status: 'unavailable', db: 'error' }, { status: 503, headers });
  }
}
