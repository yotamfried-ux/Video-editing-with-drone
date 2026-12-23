'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { CheckoutShell, type ShellIcon } from '../CheckoutShell';

const POLL_MS = 3000;
/** The payment webhook normally lands within seconds; after this the customer gets a manual retry. */
const MAX_POLLS = 40;

type State = 'verifying' | 'preparing' | 'ready' | 'slow' | 'missing' | 'error';

const COPY: Record<State, { icon: ShellIcon; title: string; body: string }> = {
  verifying: { icon: 'wait', title: 'Confirming your payment…', body: 'This usually takes a few seconds. Keep this page open.' },
  preparing: { icon: 'wait', title: 'Payment confirmed', body: 'We are preparing your full clip. The download appears here as soon as it is ready.' },
  ready: { icon: 'ok', title: 'Your clip is ready', body: 'Full length, full quality, no watermark.' },
  slow: { icon: 'info', title: 'This is taking longer than usual', body: 'If you were charged, your purchase is safe. Check again in a minute, or contact support from your profile.' },
  missing: { icon: 'error', title: 'Payment not found', body: 'This link does not belong to a payment. If you were charged, contact support from your profile.' },
  error: { icon: 'error', title: 'Could not check your payment', body: 'Check your connection and try again. You will not be charged twice.' },
};

export default function CheckoutSuccessPage() {
  const [state, setState] = useState<State>('verifying');
  const [downloadUrl, setDownloadUrl] = useState<string | null>(null);
  const run = useRef(0);

  const check = useCallback(async () => {
    const current = ++run.current;
    const query = new URLSearchParams(window.location.search);
    const sessionId = query.get('session_id');
    if (!sessionId) { setState('missing'); return; }
    const provider = query.get('provider');
    const url = `/api/checkout/session?session_id=${encodeURIComponent(sessionId)}${provider ? `&provider=${encodeURIComponent(provider)}` : ''}`;
    setState('verifying');
    let failures = 0;
    for (let i = 0; i < MAX_POLLS; i += 1) {
      try {
        const res = await fetch(url, { cache: 'no-store' });
        if (run.current !== current) return;
        if (res.status === 404) { setState('missing'); return; }
        // 429 is our own rate limit: wait for the next round instead of alarming the customer.
        if (!res.ok && res.status !== 429) throw new Error(String(res.status));
        if (res.ok) {
          failures = 0;
          const body = await res.json();
          if (body.delivery_ready && body.download_url) {
            setDownloadUrl(body.download_url);
            setState('ready');
            return;
          }
          setState(body.paid ? 'preparing' : 'verifying');
        }
      } catch {
        failures += 1;
        if (run.current !== current) return;
        if (failures >= 3) { setState('error'); return; }
      }
      await new Promise((resolve) => setTimeout(resolve, POLL_MS));
      if (run.current !== current) return;
    }
    setState('slow');
  }, []);

  useEffect(() => {
    void check();
    return () => { run.current += 1; };
  }, [check]);

  const { icon, title, body } = COPY[state];
  return (
    <CheckoutShell
      icon={icon}
      title={title}
      actions={(
        <>
          {downloadUrl && state === 'ready' ? <a className="primary" href={downloadUrl}>Download full clip</a> : null}
          {state === 'slow' || state === 'error' ? <button className="primary" type="button" onClick={() => { void check(); }}>Check again</button> : null}
          <a className="secondary" href="/discover">Back to the clips</a>
          <a className="secondary" href="sportreel://">Open in the mobile app</a>
        </>
      )}
    >
      {body}
    </CheckoutShell>
  );
}
