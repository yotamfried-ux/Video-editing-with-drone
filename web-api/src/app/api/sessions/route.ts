import { NextRequest, NextResponse } from 'next/server';
import { supabaseAdmin } from '@/lib/supabase-admin';
import { clampIntParam } from '@/lib/validate';
import { createR2SignedGetUrl } from '@/lib/r2-storage';

/** A signed link to the watermarked preview, so the card can show a frame of the clip. Never the full file. */
function posterUrl(storagePath: string | null, expiresAt: string): string | null {
  if (!storagePath || new Date(expiresAt) < new Date()) return null;
  try {
    return createR2SignedGetUrl(storagePath, 3600);
  } catch {
    return null;
  }
}

export async function GET(req: NextRequest) {
  const { searchParams } = new URL(req.url);
  // Clamp before building the range: NaN/negative values would otherwise reach
  // PostgREST as an invalid Range (e.g. offset=NaN or offset=-20).
  const page = clampIntParam(searchParams.get('page'), 1, 1, 10_000);
  const limit = clampIntParam(searchParams.get('limit'), 20, 1, 50);
  const sport = searchParams.get('sport');
  const offset = (page - 1) * limit;

  let query = supabaseAdmin
    .from('reels')
    .select('id, token, sport, recording_date, stream_uid, status, expires_at, created_at, storage_path')
    .in('status', ['published', 'viewed', 'sold'])
    .order('recording_date', { ascending: false })
    .order('created_at', { ascending: false })
    .range(offset, offset + limit - 1);

  if (sport) query = query.eq('sport', sport);

  const { data: rows, error } = await query;
  if (error) return NextResponse.json({ error: error.message }, { status: 500 });

  const reels = (rows ?? []).map(({ storage_path, ...reel }) => ({
    ...reel,
    preview_url: posterUrl(storage_path, reel.expires_at),
  }));

  // Group by date + sport
  const grouped = new Map<string, { recording_date: string; sport: string; reels: typeof reels }>();
  for (const reel of reels) {
    const key = `${reel.recording_date}__${reel.sport}`;
    if (!grouped.has(key)) {
      grouped.set(key, { recording_date: reel.recording_date, sport: reel.sport ?? '', reels: [] });
    }
    grouped.get(key)!.reels.push(reel);
  }

  // hasMore is based on raw reel count — sessions are grouped, so their
  // length says nothing about whether another page of reels exists.
  return NextResponse.json({
    sessions: [...grouped.values()],
    hasMore: reels.length === limit,
  });
}
