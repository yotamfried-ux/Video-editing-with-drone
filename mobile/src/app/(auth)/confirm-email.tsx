import React, { useState } from 'react';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { Button } from '@/shared/components/Button';
import { Banner } from '@/shared/components/Banner';
import { AuthScreen } from '@/features/auth/components/AuthScreen';
import { MailBadge } from '@/features/auth/components/MailBadge';
import { authErrorMessage } from '@/shared/lib/authErrors';
import { confirmEmail, refreshEmailVerified } from '@/shared/lib/firebase';

/** Opened from the confirmation message. It waits for a press: mail scanners open links by themselves. */
export default function ConfirmEmailScreen() {
  const router = useRouter();
  const { code } = useLocalSearchParams<{ code?: string }>();
  const [state, setState] = useState<'ready' | 'done' | 'failed'>(code ? 'ready' : 'failed');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('This link is not complete. Open it again from the email.');
  const [signedIn, setSignedIn] = useState(false);

  const confirm = async () => {
    setLoading(true);
    let failure: unknown = null;
    try {
      await confirmEmail(code ?? '');
    } catch (err) {
      failure = err;
    }
    // A second press on the same link fails, although the address is confirmed.
    const here = await refreshEmailVerified().catch(() => false);
    setSignedIn(here);
    if (failure && !here) setError(authErrorMessage(failure));
    setState(failure && !here ? 'failed' : 'done');
    setLoading(false);
  };

  const next = () => router.replace(signedIn ? '/(auth)/register?step=profile' : '/(auth)/login');
  const home = () => router.replace('/(tabs)/discover');

  if (state === 'done') {
    return (
      <AuthScreen title="Email confirmed" subtitle={signedIn ? 'One last step: your name.' : 'Sign in to continue.'} onBack={home} top={<MailBadge done />}>
        <Button testID="confirm-email-next" label={signedIn ? 'Continue' : 'Sign In'} onPress={next} />
      </AuthScreen>
    );
  }
  if (state === 'failed') {
    return (
      <AuthScreen title="The link did not work" subtitle="Sign in and we will send you a new one." onBack={home}>
        <Banner tone="error" testID="confirm-email-error">{error}</Banner>
        <Button testID="confirm-email-login" label="Sign In" onPress={() => router.replace('/(auth)/login')} />
      </AuthScreen>
    );
  }
  return (
    <AuthScreen title="Confirm your email" subtitle="One tap and your SportReel account is ready." onBack={home} top={<MailBadge />}>
      <Button testID="confirm-email-submit" label="Confirm my email" onPress={confirm} loading={loading} />
    </AuthScreen>
  );
}
