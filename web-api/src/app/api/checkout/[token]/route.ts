import { NextRequest, NextResponse } from 'next/server';
import { supabaseAdmin } from '@/lib/supabase-admin';
import { enforceRateLimit } from '@/lib/ratelimit';
import { activeProvider } from '@/lib/payments/registry';
import { PaymentProviderNotConfiguredError } from '@/lib/payments/types';
import { priceForSport } from '@/lib/pricing';
import { userIdFromRequest } from '@/lib/user-auth';

const PUBLIC_ID_RE = /^[A-Za-z0-9_-]{8,80}$/;

function baseUrl(req: NextRequest): string {
  const configured = process.env.NEXT_PUBLIC_APP_DOMAIN || process.env.APP_DOMAIN;
  if (configured) {
    const normalized = configured.startsWith('http://') || configured.startsWith('https://')
      ? configured.replace(/\/$/, '')
      : `https://${configured.replace(/\/$/, '')}`;
    // Only use an explicitly configured domain when it is actually the host serving this app.
    // This prevents successful checkouts from redirecting to a stale/unrouted domain.
    if (new URL(normalized).host === req.nextUrl.host) return normalized;
  }
  return req.nextUrl.origin.replace(/\/$/, '');
}

export async function POST(
  req: NextRequest,
  { params }: { params: Promise<{ token: string }> },
) {
  const limited = await enforceRateLimit(req, 'checkout-create', 20, 60);
  if (limited) return limited;

  const { token } = await params;
  if (!PUBLIC_ID_RE.test(token)) {
    return NextResponse.json({ error: 'Not found' }, { status: 404 });
  }

  const { data: reel, error } = await supabaseAdmin
    .from('reels')
    .select('id, token, sport, athlete_desc, status, expires_at, storage_path')
    .eq('token', token)
    .single();

  if (error || !reel) return NextResponse.json({ error: 'Not found' }, { status: 404 });
  if (reel.status === 'sold') {
    return NextResponse.json({ error: 'This clip was already sold' }, { status: 409 });
  }
  if (reel.status === 'expired' || new Date(reel.expires_at) < new Date()) {
    return NextResponse.json({ error: 'This clip has expired' }, { status: 410 });
  }
  if (!reel.storage_path) {
    return NextResponse.json({ error: 'File not available' }, { status: 404 });
  }

  let provider;
  try {
    provider = activeProvider();
  } catch (err) {
    if (err instanceof PaymentProviderNotConfiguredError) {
      return NextResponse.json({ error: 'Payments are not available right now' }, { status: 503 });
    }
    throw err;
  }

  let amount: number;
  try {
    amount = await priceForSport(reel.sport);
  } catch (err) {
    console.error('Checkout price unavailable', err instanceof Error ? err.message : String(err));
    return NextResponse.json({ error: 'This clip cannot be bought right now' }, { status: 503 });
  }
  const buyerId = await userIdFromRequest(req);
  const { data: purchase, error: purchaseError } = await supabaseAdmin
    .from('purchases')
    .insert({
      reel_id: reel.id,
      token,
      status: 'checkout_created',
      amount_ils: amount,
      currency: 'ils',
      metadata: { source: 'discover', provider: provider.id },
      // A signed-in buyer is recorded so the app can show them their purchase and let them follow the
      // athlete. Anonymous checkout stays possible.
      ...(buyerId ? { user_id: buyerId } : {}),
    })
    .select('id')
    .single();

  if (purchaseError || !purchase) {
    return NextResponse.json(
      { error: purchaseError?.message ?? 'Could not create purchase' },
      { status: 500 },
    );
  }

  let session;
  try {
    session = await provider.createCheckout({
      purchaseId: purchase.id,
      reelId: reel.id,
      token,
      amount,
      currency: 'ils',
      productName: `${reel.sport || 'Sport'} reel`,
      description: reel.athlete_desc || 'SportReel clip purchase',
      baseUrl: baseUrl(req),
    });
  } catch {
    // The customer never saw a payment page: close the row so it is not left pending.
    await supabaseAdmin.from('purchases').update({ status: 'failed' }).eq('id', purchase.id);
    return NextResponse.json({ error: 'Could not start checkout' }, { status: 502 });
  }

  // The session-id column predates the plugin layer; it holds the active provider's session id.
  const { error: updateError } = await supabaseAdmin
    .from('purchases')
    .update({ stripe_checkout_session_id: session.sessionId })
    .eq('id', purchase.id);

  if (updateError) return NextResponse.json({ error: updateError.message }, { status: 500 });

  const { error: eventError } = await supabaseAdmin.from('analytics_events').insert({
    event_type: 'checkout_started',
    reel_id: reel.id,
    payment_id: purchase.id,
  });
  if (eventError) console.error('Could not record checkout_started', eventError.message);

  return NextResponse.json({
    provider: provider.id,
    checkout_url: session.url,
    session_id: session.sessionId,
    purchase_id: purchase.id,
    amount_ils: amount,
    currency: 'ils',
  });
}
