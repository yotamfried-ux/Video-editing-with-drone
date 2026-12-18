import { NextRequest, NextResponse } from 'next/server';
import { userIdFromRequest } from '@/lib/user-auth';
import { pgQuery } from '@/lib/supabase-admin';
import { enforceRateLimit } from '@/lib/ratelimit';

interface SupportTicketRow {
  id: string;
  user_id: string;
  message: string;
}

const MAX_MESSAGE_LENGTH = 2000;

export async function POST(req: NextRequest) {
  const limited = await enforceRateLimit(req, 'support-tickets', 10, 60);
  if (limited) return limited;

  const userId = await userIdFromRequest(req);
  if (!userId) {
    return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
  }

  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: 'Invalid JSON body' }, { status: 400 });
  }

  const rawMessage =
    body && typeof body === 'object' && 'message' in body
      ? (body as { message?: unknown }).message
      : undefined;

  if (typeof rawMessage !== 'string') {
    return NextResponse.json({ error: 'Message is required' }, { status: 400 });
  }

  const message = rawMessage.trim();
  if (!message) {
    return NextResponse.json({ error: 'Message cannot be empty' }, { status: 400 });
  }
  if (message.length > MAX_MESSAGE_LENGTH) {
    return NextResponse.json(
      { error: `Message must be at most ${MAX_MESSAGE_LENGTH} characters` },
      { status: 400 },
    );
  }

  try {
    const result = await pgQuery<SupportTicketRow>(
      `INSERT INTO public.support_tickets (user_id, message)
       VALUES ($1, $2)
       RETURNING id, user_id, message`,
      [userId, message],
    );
    return NextResponse.json({ data: result.rows[0] ?? null }, { status: 201 });
  } catch {
    return NextResponse.json({ error: 'Could not submit support ticket' }, { status: 500 });
  }
}
