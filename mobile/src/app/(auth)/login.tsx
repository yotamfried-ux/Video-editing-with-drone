import React, { useRef, useState } from 'react';
import { Pressable, StyleSheet, type TextInput } from 'react-native';
import { useRouter } from 'expo-router';
import { Text } from '@/shared/components/Text';
import { Button } from '@/shared/components/Button';
import { Banner } from '@/shared/components/Banner';
import { FormField } from '@/shared/components/FormField';
import { AuthScreen } from '@/features/auth/components/AuthScreen';
import { useAuthEmail } from '@/features/auth/lib/authEmail';
import { authedFetch } from '@/shared/lib/authedFetch';
import { sessionClient } from '@/shared/lib/session';
import { goBack } from '@/shared/lib/goBack';
import { ui } from '@/shared/lib/ui';
import { Colors, Spacing } from '@/shared/constants/theme';

export default function LoginScreen() {
  const router = useRouter();
  const { email, setEmail } = useAuthEmail();
  const passwordRef = useRef<TextInput>(null);
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const login = async () => {
    if (loading || !email.trim() || !password) return;
    setLoading(true);
    setError(null);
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

  return (
    <AuthScreen title="Welcome Back" subtitle="Sign in to view your highlights" onBack={() => goBack(router)}>
      <FormField
        testID="login-email"
        label="Email"
        value={email}
        onChangeText={setEmail}
        keyboardType="email-address"
        autoComplete="email"
        returnKeyType="next"
        onSubmitEditing={() => passwordRef.current?.focus()}
      />
      <FormField
        inputRef={passwordRef}
        testID="login-password"
        label="Password"
        value={password}
        onChangeText={setPassword}
        secure
        autoComplete="current-password"
        returnKeyType="go"
        onSubmitEditing={login}
      />
      <Pressable testID="login-forgot" accessibilityRole="link" onPress={() => router.push('/(auth)/reset')} style={styles.forgot}>
        <Text variant="body" color={Colors.accent} {...ui('link')}>Forgot password?</Text>
      </Pressable>
      {error ? <Banner tone="error" testID="login-error">{error}</Banner> : null}
      <Button testID="login-submit" label="Sign In" onPress={login} loading={loading} disabled={!email.trim() || !password} />
      <Button
        testID="login-create-account"
        label="Create Account"
        onPress={() => router.push('/(auth)/register')}
        variant="ghost"
      />
    </AuthScreen>
  );
}

const styles = StyleSheet.create({
  forgot: { alignSelf: 'flex-end', minHeight: 44, justifyContent: 'center', paddingHorizontal: Spacing.xs },
});
