import { createHash } from 'crypto';
import { NextRequest, NextResponse } from 'next/server';
import { sendConfirmAddressEmail, sendNewPasswordEmail } from '@/lib/email';
import { addressToConfirm, createEmailCode } from '@/lib/firebase-auth';
import { enforceRateLimit } from '@/lib/ratelimit';

const WINDOW_SEC = 900;

/**
 * Sends the confirmation or new-password message from our own domain. A confirmation goes only to the address of the
 * signed-in caller. A reset answers the same whether or not the address has an account. 503 tells the app to have
 * Firebase send its own message instead.
 */
export async function POST(req: NextRequest) {
  const limited = await enforceRateLimit(req, 'auth-email', 20, WINDOW_SEC);
  if (limited) return limited;

  const body = (await req.json().catch(() => null)) as { kind?: unknown; email?: unknown } | null;
  try {
    let email: string;
    if (body?.kind === 'confirm') {
      const caller = await addressToConfirm(req);
      if (!caller) return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
      if (caller.confirmed) return NextResponse.json({ ok: true });
      email = caller.email;
    } else if (body?.kind === 'reset') {
      email = typeof body.email === 'string' ? body.email.trim() : '';
      if (email.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
        return NextResponse.json({ error: 'Invalid email' }, { status: 400 });
      }
    } else {
      return NextResponse.json({ error: 'Invalid kind' }, { status: 400 });
    }

    // Per address as well, so that nobody can fill a stranger's inbox. The key holds no address.
    const recipient = createHash('sha256').update(email.toLowerCase()).digest('hex');
    const full = await enforceRateLimit(req, `auth-email-${body.kind}`, 5, WINDOW_SEC, recipient);
    if (full) return full;

    const code = await createEmailCode(body.kind, email);
    if (code) await (body.kind === 'confirm' ? sendConfirmAddressEmail : sendNewPasswordEmail)(email, code);
    return NextResponse.json({ ok: true });
  } catch (error) {
    // Codes and provider messages only: never the address or the link.
    console.error('Sign-in email not sent', (error as { code?: string }).code ?? (error instanceof Error ? error.message : 'unknown'));
    return NextResponse.json({ error: 'Email service unavailable' }, { status: 503 });
  }
}
