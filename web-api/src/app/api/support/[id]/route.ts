import { NextRequest, NextResponse } from 'next/server';
import { dbClient } from '@/lib/database';
import { sendSupportReplyEmail } from '@/lib/email';
import { requireOperator } from '@/lib/operator-auth';
import { enforceRateLimit } from '@/lib/ratelimit';

export async function PATCH(
  req: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  // Operator-only: replying to a support ticket impersonates SportReel support
  // and e-mails the customer. Without this guard anyone could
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

  const { data: ticket } = await dbClient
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

  // The reply is saved either way; the answer says whether the customer was also told by e-mail.
  let emailed = false;
  if (ticket.user_id) {
    const { data: user } = await dbClient.from('app_users').select('email').eq('id', ticket.user_id).maybeSingle();
    if (user?.email) {
      try {
        await sendSupportReplyEmail(String(user.email), reply);
        emailed = true;
      } catch (error) {
        console.error('Support reply e-mail failed:', error instanceof Error ? error.message : 'unknown error');
      }
    }
  }

  return NextResponse.json({ ok: true, emailed });
}
