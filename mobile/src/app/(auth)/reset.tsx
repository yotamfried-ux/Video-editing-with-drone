import React, { useState } from 'react';
import { StyleSheet, View } from 'react-native';
import { useRouter } from 'expo-router';
import { Text } from '@/shared/components/Text';
import { Button } from '@/shared/components/Button';
import { Banner } from '@/shared/components/Banner';
import { FormField } from '@/shared/components/FormField';
import { AuthScreen } from '@/features/auth/components/AuthScreen';
import { MailBadge } from '@/features/auth/components/MailBadge';
import { useAuthEmail } from '@/features/auth/lib/authEmail';
import { useCooldown } from '@/features/auth/hooks/useCooldown';
import { sessionClient } from '@/shared/lib/session';
import { goBack } from '@/shared/lib/goBack';
import { Colors, Radius, Spacing } from '@/shared/constants/theme';

export default function ResetPasswordScreen() {
  const router = useRouter();
  const { email, setEmail } = useAuthEmail();
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const cooldown = useCooldown();

  const send = async () => {
    const address = email.trim();
    if (!address) {
      setError('Enter your email address.');
      return;
    }
    setLoading(true);
    setError(null);
    const { error: e } = await sessionClient.auth.resetPasswordForEmail(address);
    setLoading(false);
    // The same answer for an unknown address: this screen must not reveal who has an account.
    if (e && e.code !== 'auth/user-not-found') {
      setError(e.message);
      return;
    }
    setSentTo(address);
    cooldown.start();
  };

  const back = () => goBack(router, '/(auth)/login');

  if (sentTo) {
    return (
      <AuthScreen
        title="Check your email"
        subtitle={<>If <Text variant="body">{sentTo}</Text> has an account, a link to choose a new password is on its way.</>}
        onBack={back}
        top={<MailBadge />}
      >
        <View testID="reset-sent" style={styles.help}>
          <Text variant="title">Nothing arrived after a few minutes?</Text>
          <Text variant="body" color={Colors.textSecondary}>1. Look in the spam folder.</Text>
          <Text variant="body" color={Colors.textSecondary}>2. Check that the address above is the one you signed up with.</Text>
          <Text variant="body" color={Colors.textSecondary}>
            3. Signed up before 18 December 2026? We changed our sign-in system then, and you may need to create your account again.
          </Text>
        </View>
        {error ? <Banner tone="error" testID="reset-error">{error}</Banner> : null}
        <Button testID="reset-login" label="Back to sign in" onPress={() => router.replace('/(auth)/login')} />
        <Button
          testID="reset-again"
          label={cooldown.left > 0 ? `Send again in ${cooldown.left}s` : 'Send again'}
          disabled={cooldown.left > 0}
          loading={loading}
          onPress={send}
          variant="secondary"
        />
        <Button testID="reset-create-account" label="Create Account" onPress={() => router.replace('/(auth)/register')} variant="ghost" />
      </AuthScreen>
    );
  }

  return (
    <AuthScreen title="Reset password" subtitle="We will e-mail you a link to choose a new one." onBack={back}>
      <FormField
        testID="reset-email"
        label="Email"
        value={email}
        onChangeText={setEmail}
        keyboardType="email-address"
        autoComplete="email"
        returnKeyType="go"
        onSubmitEditing={send}
        error={error}
      />
      <Button testID="reset-send" label="Send the link" onPress={send} loading={loading} disabled={!email.trim()} />
    </AuthScreen>
  );
}

const styles = StyleSheet.create({
  help: {
    gap: Spacing.xs, padding: Spacing.md, borderRadius: Radius.lg, marginBottom: Spacing.sm,
    backgroundColor: Colors.card, borderWidth: 1, borderColor: Colors.cardBorder,
  },
});
