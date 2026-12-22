import { NextRequest, NextResponse } from 'next/server';
import { supabaseAdmin } from '@/lib/supabase-admin';
import { requireOperator } from '@/lib/operator-auth';
import { enforceRateLimit } from '@/lib/ratelimit';

export async function PATCH(
  req: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  // Operator-only: replying to a support ticket impersonates SportReel support
  // and pushes a notification to the athlete. Without this guard anyone could
  // forge replies (phishing). Mirrors the gate on /api/pricing. Authorize before
  // rate limiting so a rejected caller causes no backend write.
  if (!requireOperator(req)) {
    return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
  }

  const limited = await enforceRateLimit(req, 'support', 20, 60);
  if (limited) return limited;

  const { id } = await params;
  const { reply } = await req.json();

  if (!reply?.trim()) {
    return NextResponse.json({ error: 'Reply text required' }, { status: 400 });
  }

  const { data: ticket } = await supabaseAdmin
    .from('support_tickets')
    .update({
      operator_reply: reply,
      status: 'replied',
      replied_at: new Date().toISOString(),
    })
    .eq('id', id)
    .select('user_id')
    .single();

  if (!ticket) return NextResponse.json({ error: 'Ticket not found' }, { status: 404 });

  // Push notification to every device the athlete registered (see /api/push-token).
  const { data: devices } = ticket.user_id
    ? await supabaseAdmin.from('push_tokens').select('token').eq('user_id', ticket.user_id)
    : { data: [] };
  const messages = (devices ?? []).map((device) => ({
    to: device.token as string,
    title: 'Support reply from SportReel',
    body: 'We replied to your support request. Tap to view.',
    data: { screen: 'support' },
  }));

  if (messages.length > 0) {
    await fetch('https://exp.host/--/api/v2/push/send', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(messages),
    }).catch(() => {}); // non-critical
  }

  return NextResponse.json({ ok: true });
}
