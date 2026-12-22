import { NextRequest, NextResponse } from 'next/server';
import { notifyFollowers } from '@/lib/athletes';
import { dbClient } from '@/lib/database';
import { requireOperator } from '@/lib/operator-auth';
import { enforceRateLimit } from '@/lib/ratelimit';

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Called by the delivery job after a reel is published. Safe to repeat: nobody is told twice about one reel. */
export async function POST(req: NextRequest) {
  if (!requireOperator(req)) return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
  const limited = await enforceRateLimit(req, 'notify-followers', 60, 60);
  if (limited) return limited;

  const body = await req.json().catch(() => null);
  const reelId = typeof body?.reel_id === 'string' ? body.reel_id : '';
  if (!UUID_RE.test(reelId)) return NextResponse.json({ error: 'A valid reel_id is required' }, { status: 400 });

  const { data: reel } = await dbClient.from('reels').select('athlete_id,status').eq('id', reelId).maybeSingle();
  if (!reel) return NextResponse.json({ error: 'Reel not found' }, { status: 404 });
  const open = reel.status === 'published' || reel.status === 'viewed';
  const notified = open && reel.athlete_id ? await notifyFollowers(String(reel.athlete_id), reelId) : 0;
  return NextResponse.json({ ok: true, notified });
}
