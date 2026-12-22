import React, { useState } from 'react';
import {
  StyleSheet,
  KeyboardAvoidingView,
  Platform,
} from 'react-native';
import { useRouter } from 'expo-router';
import { SafeArea } from '@/shared/components/SafeArea';
import { Text } from '@/shared/components/Text';
import { Button } from '@/shared/components/Button';
import { Spacer } from '@/shared/components/Spacer';
import { FormField } from '@/shared/components/FormField';
import { authedFetch } from '@/shared/lib/authedFetch';
import { sessionClient } from '@/shared/lib/session';
import { Colors, Spacing } from '@/shared/constants/theme';

export default function LoginScreen() {
  const router = useRouter();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const login = async () => {
    setLoading(true);
    setError(null);
    setNotice(null);
    const { data, error: e } = await sessionClient.auth.signInWithPassword({
      email: email.trim(),
      password,
    });
    if (e) {
      setError(e.message);
      setLoading(false);
      return;
    }
    if (!data?.user.email_verified) {
      router.replace('/(auth)/register?step=profile');
      setLoading(false);
      return;
    }
    // Resume onboarding if the profile was never completed (e.g. the user
    // signed up but closed the app before entering their name).
    let needsName = false;
    try {
      const res = await authedFetch<{ data: { name: string | null } | null }>('/api/me/profile');
      needsName = !res.data?.name;
    } catch {
      // The profile could not be read: that is not a reason to ask for the name again.
    }
    router.replace(needsName ? '/(auth)/register?step=profile' : '/(tabs)/discover');
    setLoading(false);
  };

  const resetPassword = async () => {
    setError(null);
    setNotice(null);
    if (!email.trim()) {
      setError('Enter your email above, then press "Forgot password?" again.');
      return;
    }
    const { error: e } = await sessionClient.auth.resetPasswordForEmail(email.trim());
    // The same answer for an unknown address: this screen must not reveal who has an account.
    if (e && e.code !== 'auth/user-not-found') setError(e.message);
    else setNotice('If there is an account with this email, a reset link is on its way.');
  };

  return (
    <SafeArea width="form">
      <KeyboardAvoidingView
        behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
        style={styles.container}
      >
        <Text variant="display" style={{ textAlign: 'center' }}>
          Welcome Back
        </Text>
        <Text
          variant="body"
          color={Colors.textSecondary}
          style={{ textAlign: 'center' }}
        >
          Sign in to view your highlights
        </Text>
        <Spacer size={Spacing.xl} />
        <FormField
          testID="login-email"
          label="Email"
          value={email}
          onChangeText={setEmail}
          keyboardType="email-address"
          autoComplete="email"
          returnKeyType="next"
        />
        <FormField
          testID="login-password"
          label="Password"
          value={password}
          onChangeText={setPassword}
          secure
          autoComplete="password"
          returnKeyType="go"
          onSubmitEditing={login}
          error={error}
        />
        {notice ? <Text testID="login-notice" variant="caption" color={Colors.success}>{notice}</Text> : null}
        <Text testID="login-forgot" variant="caption" color={Colors.accent} onPress={() => { void resetPassword(); }} style={{ alignSelf: 'flex-end', paddingVertical: Spacing.sm }}>
          Forgot password?
        </Text>
        <Spacer size={Spacing.sm} />
        <Button testID="login-submit" label="Sign In" onPress={login} loading={loading} disabled={!email.trim() || !password} />
        <Spacer size={Spacing.sm} />
        <Button
          testID="login-create-account"
          label="Create Account"
          onPress={() => router.push('/(auth)/register')}
          variant="ghost"
        />
      </KeyboardAvoidingView>
    </SafeArea>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    padding: Spacing.xl,
    justifyContent: 'center',
    gap: Spacing.sm,
  },
});
