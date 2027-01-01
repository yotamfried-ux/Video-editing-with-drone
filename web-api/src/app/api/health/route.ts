import { NextResponse } from 'next/server';
import { pingDatabase } from '@/lib/database';
import { canCheckSignIns } from '@/lib/firebase-auth';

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
    // Reported without failing the service: clips and prices work without it. A release does require it (live_check.py).
    const signIn = (await canCheckSignIns()) ? 'ok' : 'error';
    return NextResponse.json({ status: 'ok', db: 'ok', signIn, releaseSha }, { status: 200, headers });
  } catch {
    return NextResponse.json({ status: 'unavailable', db: 'error', releaseSha }, { status: 503, headers });
  }
}
