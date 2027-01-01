import React, { useEffect, useState } from 'react';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { Text } from '@/shared/components/Text';
import { Button } from '@/shared/components/Button';
import { Banner } from '@/shared/components/Banner';
import { FormField } from '@/shared/components/FormField';
import { AuthScreen } from '@/features/auth/components/AuthScreen';
import { MailBadge } from '@/features/auth/components/MailBadge';
import { PasswordRule } from '@/features/auth/components/PasswordRule';
import { MIN_PASSWORD } from '@/features/auth/hooks/useRegistration';
import { useAuthEmail } from '@/features/auth/lib/authEmail';
import { authErrorMessage } from '@/shared/lib/authErrors';
import { emailOfResetCode, setNewPassword } from '@/shared/lib/firebase';

/** Opened from the "forgot password" message. */
export default function NewPasswordScreen() {
  const router = useRouter();
  const { code } = useLocalSearchParams<{ code?: string }>();
  const { email, setEmail } = useAuthEmail();
  const [state, setState] = useState<'checking' | 'ready' | 'done' | 'failed'>('checking');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    emailOfResetCode(code ?? '')
      .then((address) => { setEmail(address); setState('ready'); })
      .catch((err) => { setError(authErrorMessage(err)); setState('failed'); });
  }, [code, setEmail]);

  const save = async () => {
    if (loading) return;
    if (password.length < MIN_PASSWORD) {
      setError(`Password must be at least ${MIN_PASSWORD} characters`);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      await setNewPassword(code ?? '', password);
      setState('done');
    } catch (err) {
      setError(authErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  const login = () => router.replace('/(auth)/login');

  if (state === 'done') {
    return (
      <AuthScreen title="Password changed" subtitle="Sign in with your new password." onBack={login} top={<MailBadge done />}>
        <Button testID="new-password-login" label="Sign In" onPress={login} />
      </AuthScreen>
    );
  }
  if (state === 'failed') {
    return (
      <AuthScreen title="The link did not work" subtitle="A link works once, for one hour." onBack={login}>
        {error ? <Banner tone="error" testID="new-password-error">{error}</Banner> : null}
        <Button testID="new-password-again" label="Send a new link" onPress={() => router.replace('/(auth)/reset')} />
      </AuthScreen>
    );
  }
  return (
    <AuthScreen
      title="Choose a new password"
      subtitle={state === 'ready' ? <>For <Text variant="body">{email}</Text></> : 'Checking your link…'}
      onBack={login}
    >
      <FormField
        testID="new-password-input"
        label="New password"
        value={password}
        onChangeText={setPassword}
        secure
        autoComplete="new-password"
        returnKeyType="go"
        onSubmitEditing={save}
      />
      <PasswordRule met={password.length >= MIN_PASSWORD} label={`At least ${MIN_PASSWORD} characters`} />
      {error ? <Banner tone="error">{error}</Banner> : null}
      <Button testID="new-password-save" label="Save password" onPress={save} loading={loading} disabled={state !== 'ready'} />
    </AuthScreen>
  );
}
