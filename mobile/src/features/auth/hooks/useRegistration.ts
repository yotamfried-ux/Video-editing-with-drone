import { useCallback, useEffect, useState } from 'react';
import { authedFetch } from '@/shared/lib/authedFetch';
import { authErrorMessage } from '@/shared/lib/authErrors';
import { refreshEmailVerified, sendVerificationEmail } from '@/shared/lib/firebase';
import { sessionClient } from '@/shared/lib/session';
import { useAuthStore } from '@/shared/hooks/useAuth';
import { useAuthEmail } from '@/features/auth/lib/authEmail';
import { useCooldown } from '@/features/auth/hooks/useCooldown';

/** The shortest password the sign-in service accepts. */
export const MIN_PASSWORD = 6;

/** The API accepts only verified emails, so verification comes before anything that is saved on the server. */
export type RegistrationStep = 'credentials' | 'verify' | 'profile' | 'done';

export function useRegistration(initialStep: 'credentials' | 'profile' = 'credentials') {
  const [step, setStep] = useState<RegistrationStep>('credentials');
  const { email, setEmail } = useAuthEmail();
  const resend = useCooldown();
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Resuming (from sign-in, or after a page reload): continue at the first step that is still missing.
  useEffect(() => {
    if (initialStep === 'credentials') return;
    sessionClient.auth.getUser().then(({ data: { user } }) => {
      if (!user) return;
      setEmail(user.email ?? '');
      setStep(user.email_verified ? 'profile' : 'verify');
    });
  }, [initialStep, setEmail]);

  const submitCredentials = async () => {
    if (loading) return;
    if (!email.trim()) {
      setError('Enter your email address.');
      return;
    }
    if (password.length < MIN_PASSWORD) {
      setError(`Password must be at least ${MIN_PASSWORD} characters`);
      return;
    }
    setLoading(true);
    setError(null);
    const { data, error: signUpError } = await sessionClient.auth.signUp({ email: email.trim(), password });
    setLoading(false);
    if (signUpError) {
      setError(signUpError.message);
      return;
    }
    setStep(data?.user?.email_verified ? 'profile' : 'verify');
  };

  const checkVerified = useCallback(async (quiet = false) => {
    if (!quiet) {
      setLoading(true);
      setError(null);
      setNotice(null);
    }
    try {
      if (await refreshEmailVerified()) {
        // Firebase announces a sign-in, not a confirmation: tell the other screens.
        const { data } = await sessionClient.auth.getSession();
        useAuthStore.getState().setSession(data.session);
        setError(null);
        setNotice(null);
        setStep('profile');
      } else if (!quiet) {
        setError('Not verified yet. Open the link in the email, then try again.');
      }
    } catch (err) {
      if (!quiet) setError(authErrorMessage(err));
    } finally {
      if (!quiet) setLoading(false);
    }
  }, []);

  // The link opens in another tab or app: notice it without making the user press anything.
  useEffect(() => {
    if (step !== 'verify') return;
    const timer = setInterval(() => { void checkVerified(true); }, 5000);
    return () => clearInterval(timer);
  }, [step, checkVerified]);

  const resendVerification = async () => {
    setError(null);
    setNotice(null);
    try {
      await sendVerificationEmail();
      setNotice('Sent. It can take a minute to arrive.');
      resend.start();
    } catch (err) {
      setError(authErrorMessage(err));
    }
  };

  const useAnotherEmail = async () => {
    await sessionClient.auth.signOut();
    setPassword('');
    setError(null);
    setNotice(null);
    setStep('credentials');
  };

  const submitProfile = async () => {
    if (!name.trim()) {
      setError('Please enter your name');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      await authedFetch<{ data: { name: string | null } | null }>('/api/me/profile', {
        method: 'PUT',
        body: JSON.stringify({ name: name.trim() }),
      });
      setStep('done');
    } catch {
      setError('Could not save your name. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  return {
    step, email, setEmail, password, setPassword, name, setName, loading, error, notice,
    resendIn: resend.left,
    submitCredentials, checkVerified, resendVerification, useAnotherEmail, submitProfile,
  };
}
