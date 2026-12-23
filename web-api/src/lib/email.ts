import { Resend } from 'resend';

const FROM = process.env.RESEND_FROM_EMAIL ?? 'onboarding@resend.dev';
const APP_URL = process.env.APP_DOMAIN
  ? `https://${process.env.APP_DOMAIN}`
  : 'https://sportreel.d2ryf.com';

const resend = () => new Resend(process.env.RESEND_API_KEY);

export async function sendReelReadyEmail(to: string, reelId: string) {
  const { error } = await resend().emails.send({
    from: `SportReel <${FROM}>`,
    to,
    subject: 'Your SportReel highlight is ready! 🎬',
    html: `
      <div style="font-family:sans-serif;max-width:480px;margin:0 auto">
        <h2 style="color:#5B6EF5">Your highlight reel is ready</h2>
        <p>We finished editing your highlight reel and it's ready to watch.</p>
        <a href="${APP_URL}/reel/${reelId}"
           style="display:inline-block;padding:12px 24px;background:#5B6EF5;color:#fff;border-radius:8px;text-decoration:none;font-weight:600">
          Watch your reel
        </a>
        <p style="color:#888;font-size:12px;margin-top:24px">SportReel · Unsubscribe</p>
      </div>`,
  });
  if (error) throw new Error(`Resend email send failed: ${error.message}`);
}

export async function sendPaymentConfirmEmail(to: string, reelId: string, amountIls: number) {
  const { error } = await resend().emails.send({
    from: `SportReel <${FROM}>`,
    to,
    subject: 'Payment confirmed ✓',
    html: `
      <div style="font-family:sans-serif;max-width:480px;margin:0 auto">
        <h2 style="color:#5B6EF5">Payment received</h2>
        <p>We received your payment of <strong>₪${Math.round(amountIls / 100)}</strong>.</p>
        <a href="${APP_URL}/reel/${reelId}"
           style="display:inline-block;padding:12px 24px;background:#5B6EF5;color:#fff;border-radius:8px;text-decoration:none;font-weight:600">
          Watch your reel
        </a>
        <p style="color:#888;font-size:12px;margin-top:24px">SportReel</p>
      </div>`,
  });
  if (error) throw new Error(`Resend email send failed: ${error.message}`);
}

export async function sendOperatorNotifyEmail(reelId: string, sport: string) {
  const to = process.env.NOTIFY_EMAIL ?? process.env.OWNER_EMAIL;
  if (!to) return;
  const { error } = await resend().emails.send({
    from: `SportReel <${FROM}>`,
    to,
    subject: `New reel ready for review — ${sport}`,
    html: `
      <div style="font-family:sans-serif;max-width:480px;margin:0 auto">
        <h2 style="color:#5B6EF5">New reel to review</h2>
        <p>A new <strong>${sport}</strong> highlight reel is waiting for your approval.</p>
        <a href="${APP_URL}/operator/review"
           style="display:inline-block;padding:12px 24px;background:#5B6EF5;color:#fff;border-radius:8px;text-decoration:none;font-weight:600">
          Review in app
        </a>
      </div>`,
  });
  if (error) throw new Error(`Resend email send failed: ${error.message}`);
}

/** One message to someone who asked for it in the app: a followed athlete's new clip, or an answer to their question. */
async function sendCustomerEmail(to: string, subject: string, heading: string, bodyHtml: string, link: { href: string; label: string }, footer: string) {
  const { error } = await resend().emails.send({
    from: `SportReel <${FROM}>`,
    to,
    subject,
    html: `
      <div style="font-family:sans-serif;max-width:480px;margin:0 auto">
        <h2 style="color:#5B6EF5">${heading}</h2>
        ${bodyHtml}
        <a href="${escapeHtml(link.href)}"
           style="display:inline-block;padding:12px 24px;background:#5B6EF5;color:#fff;border-radius:8px;text-decoration:none;font-weight:600">
          ${link.label}
        </a>
        <p style="color:#888;font-size:12px;margin-top:24px">${footer}</p>
      </div>`,
  });
  if (error) throw new Error(`Resend email send failed: ${error.message}`);
}

export async function sendFollowedAthleteEmail(to: string, reelToken: string, followedReelToken: string | null) {
  const stop = followedReelToken
    ? `You asked for these messages. To stop them, open <a href="${APP_URL}/reel/${encodeURIComponent(followedReelToken)}">the clip you bought</a> and switch off "Tell me about more clips of this athlete".`
    : 'You asked for these messages when you bought a clip. Write to us from the Support screen to stop them.';
  await sendCustomerEmail(to, 'New clip of an athlete you follow', 'A new clip is ready',
    '<p>There is a new SportReel clip of an athlete you follow. You can preview it now.</p>',
    { href: `${APP_URL}/reel/${encodeURIComponent(reelToken)}`, label: 'Preview the clip' }, stop);
}

export async function sendSupportReplyEmail(to: string, reply: string) {
  await sendCustomerEmail(to, 'Support reply from SportReel', 'We replied to your support request',
    `<p style="white-space:pre-wrap">${escapeHtml(reply)}</p>`,
    { href: APP_URL, label: 'Open SportReel' }, 'SportReel');
}

function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (char) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  }[char] ?? char));
}

export async function sendDeliverySummaryEmail(
  recipients: string[],
  clipsLinks: string[],
  sportType: string,
  videoName: string,
) {
  const safeSport = escapeHtml(sportType || 'sport');
  const safeVideo = escapeHtml(videoName || 'highlight reel');
  const links = clipsLinks.map((link, index) => {
    const safeLink = escapeHtml(link);
    const label = clipsLinks.length === 1 ? 'Watch / Download Reel' : `Reel ${index + 1}`;
    return `<p><a href="${safeLink}" style="display:inline-block;padding:12px 24px;background:#5B6EF5;color:#fff;border-radius:8px;text-decoration:none;font-weight:600">${label}</a></p>`;
  }).join('');

  const { data, error } = await resend().emails.send({
    from: `SportReel <${FROM}>`,
    to: recipients,
    subject: `Your ${sportType || 'SportReel'} highlights are ready 🎬`,
    html: `
      <div style="font-family:sans-serif;max-width:520px;margin:0 auto">
        <h2 style="color:#5B6EF5">Your highlight reel is ready</h2>
        <p>We finished processing <strong>${safeVideo}</strong> (${safeSport}).</p>
        ${links}
        <p style="color:#888;font-size:12px;margin-top:24px">SportReel</p>
      </div>`,
  });
  if (error) throw new Error(`Resend email send failed: ${error.message}`);
  if (!data?.id) throw new Error('Resend email send returned no message id');
  return data.id;
}
