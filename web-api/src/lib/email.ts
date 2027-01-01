import { Resend } from 'resend';
import { renderEmailHtml } from '@/lib/email-template';

// An address on our own domain: mail from a shared address is what lands in spam.
const FROM = process.env.RESEND_FROM_EMAIL ?? 'auth@sportreel.d2ryf.com';
const APP_URL = process.env.APP_DOMAIN
  ? `https://${process.env.APP_DOMAIN}`
  : 'https://sportreel.d2ryf.com';

const resend = () => new Resend(process.env.RESEND_API_KEY);

/** `text` follows the rules in email-template.ts: "label: https://…" lines are links, and the first one is the button. */
async function send(to: string | string[], subject: string, heading: string, text: string): Promise<string> {
  const { data, error } = await resend().emails.send({
    from: `SportReel <${FROM}>`,
    to,
    subject,
    html: renderEmailHtml({ heading, text }),
    text: `${heading}\n\n${text.trim()}\n\nSportReel`,
  });
  if (error) throw new Error(`Resend email send failed: ${error.message}`);
  if (!data?.id) throw new Error('Resend email send returned no message id');
  return data.id;
}

export async function sendConfirmAddressEmail(to: string, code: string) {
  await send(to, 'Confirm your email address for SportReel', 'Confirm your email address', `
One tap and your SportReel account is ready.

Confirm my email: ${APP_URL}/confirm-email?code=${encodeURIComponent(code)}

Did you not sign up for SportReel? You can ignore this message.`);
}

export async function sendNewPasswordEmail(to: string, code: string) {
  await send(to, 'Choose a new SportReel password', 'Choose a new password', `
We received a request to reset the password of your SportReel account.

Choose a new password: ${APP_URL}/new-password?code=${encodeURIComponent(code)}

The link works once, for one hour.
Did you not ask for this? Ignore this message and your password stays as it is.`);
}

export async function sendReelReadyEmail(to: string, reelId: string) {
  await send(to, 'Your SportReel highlight is ready', 'Your highlight reel is ready', `
We finished editing your highlight reel and it is ready to watch.

Watch your reel: ${APP_URL}/reel/${reelId}`);
}

export async function sendPaymentConfirmEmail(to: string, reelId: string, amountIls: number) {
  await send(to, 'Payment confirmed', 'Payment received', `
We received your payment of ₪${Math.round(amountIls / 100)}.

Watch your reel: ${APP_URL}/reel/${reelId}`);
}

export async function sendOperatorNotifyEmail(reelId: string, sport: string) {
  const to = process.env.NOTIFY_EMAIL ?? process.env.OWNER_EMAIL;
  if (!to) return;
  await send(to, `New reel ready for review — ${sport}`, 'New reel to review', `
A new ${sport} highlight reel is waiting for your approval.

Review in app: ${APP_URL}/operator/review`);
}

/** Someone who follows an athlete asked for this in the app. */
export async function sendFollowedAthleteEmail(to: string, reelToken: string, followedReelToken: string | null) {
  const stop = followedReelToken
    ? `You asked for these messages. To stop them, open the clip you bought and switch off "Tell me about more clips of this athlete".
Open the clip you bought: ${APP_URL}/reel/${encodeURIComponent(followedReelToken)}`
    : 'You asked for these messages when you bought a clip. Write to us from the Support screen to stop them.';
  await send(to, 'New clip of an athlete you follow', 'A new clip is ready', `
There is a new SportReel clip of an athlete you follow. You can preview it now.

Preview the clip: ${APP_URL}/reel/${encodeURIComponent(reelToken)}

${stop}`);
}

export async function sendSupportReplyEmail(to: string, reply: string) {
  await send(to, 'Support reply from SportReel', 'We replied to your support request', `${reply.trim()}

Open SportReel: ${APP_URL}`);
}

export async function sendDeliverySummaryEmail(
  recipients: string[],
  clipsLinks: string[],
  sportType: string,
  videoName: string,
) {
  const oneLine = (value: string) => value.replace(/\s+/g, ' ').trim();
  const links = clipsLinks.map((link, index) => `${clipsLinks.length === 1 ? 'Watch or download your reel' : `Watch reel ${index + 1}`}: ${link.trim()}`).join('\n');
  return send(recipients, `Your ${sportType || 'SportReel'} highlights are ready`, 'Your highlight reel is ready', `
We finished processing ${oneLine(videoName) || 'your video'} (${oneLine(sportType) || 'sport'}).

${links}`);
}
