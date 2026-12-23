import { NextResponse } from 'next/server';
import { pingDatabase } from '@/lib/database';

export const dynamic = 'force-dynamic';

export async function GET() {
  const headers = { 'Cache-Control': 'no-store' };
  // Set by the deploy workflow, which checks that the revision it just released is the one answering.
  const releaseSha = process.env.RELEASE_SHA || null;
  try {
    const ok = await pingDatabase();
    if (!ok) {
      return NextResponse.json({ status: 'unavailable', db: 'error', releaseSha }, { status: 503, headers });
    }
    return NextResponse.json({ status: 'ok', db: 'ok', releaseSha }, { status: 200, headers });
  } catch {
    return NextResponse.json({ status: 'unavailable', db: 'error', releaseSha }, { status: 503, headers });
  }
}
