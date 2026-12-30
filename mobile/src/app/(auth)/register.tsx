import React, { useEffect, useRef } from 'react';
import { type TextInput } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { Text } from '@/shared/components/Text';
import { Button } from '@/shared/components/Button';
import { Banner } from '@/shared/components/Banner';
import { FormField } from '@/shared/components/FormField';
import { AuthScreen } from '@/features/auth/components/AuthScreen';
import { AuthSteps } from '@/features/auth/components/AuthSteps';
import { MailBadge } from '@/features/auth/components/MailBadge';
import { PasswordRule } from '@/features/auth/components/PasswordRule';
import { MIN_PASSWORD, useRegistration } from '@/features/auth/hooks/useRegistration';
import { goBack } from '@/shared/lib/goBack';
import { ui } from '@/shared/lib/ui';
import { Colors } from '@/shared/constants/theme';

const STEPS = ['Sign-in details', 'Your email', 'Your name'] as const;

export default function RegisterScreen() {
  const router = useRouter();
  const { step: stepParam } = useLocalSearchParams<{ step?: string }>();
  const reg = useRegistration(stepParam === 'profile' ? 'profile' : 'credentials');
  const passwordRef = useRef<TextInput>(null);

  useEffect(() => {
    if (reg.step === 'done') router.replace('/(tabs)/discover');
  }, [reg.step, router]);

  const back = () => goBack(router);

  if (reg.step === 'verify') {
    return (
      <AuthScreen
        title="Check your email"
        subtitle={<>Open the link we sent to <Text variant="body">{reg.email || 'your email'}</Text></>}
        onBack={back}
        top={<><AuthSteps steps={STEPS} current={1} /><MailBadge /></>}
      >
        {reg.error ? <Banner tone="error" testID="register-verify-error">{reg.error}</Banner> : null}
        {reg.notice ? <Banner tone="ok">{reg.notice}</Banner> : null}
        <Button testID="register-verified" label="I opened the link" onPress={() => reg.checkVerified()} loading={reg.loading} />
        <Button
          testID="register-resend"
          label={reg.resendIn > 0 ? `Send again in ${reg.resendIn}s` : 'Send the email again'}
          disabled={reg.resendIn > 0}
          onPress={reg.resendVerification}
          variant="secondary"
        />
        <Button testID="register-other-email" label="Use another email" onPress={reg.useAnotherEmail} variant="ghost" />
        <Text variant="caption" color={Colors.textSecondary} style={{ textAlign: 'center' }}>
          No email? Look in the spam folder. This page continues by itself once the link is opened.
        </Text>
      </AuthScreen>
    );
  }

  if (reg.step !== 'credentials') {
    return (
      <AuthScreen title="Your Name" subtitle="Shown on your profile" onBack={back} top={<AuthSteps steps={STEPS} current={2} />}>
        <FormField
          testID="register-name"
          label="Full name"
          value={reg.name}
          onChangeText={reg.setName}
          autoCapitalize="words"
          autoComplete="name"
          returnKeyType="done"
          onSubmitEditing={reg.submitProfile}
          error={reg.error}
        />
        <Button testID="register-finish" label="Finish" onPress={reg.submitProfile} loading={reg.loading} />
      </AuthScreen>
    );
  }

  return (
    <AuthScreen title="Create Account" subtitle="Keep your clips and purchases in one place" onBack={back} top={<AuthSteps steps={STEPS} current={0} />}>
      <FormField
        testID="register-email"
        label="Email"
        value={reg.email}
        onChangeText={reg.setEmail}
        keyboardType="email-address"
        autoComplete="email"
        returnKeyType="next"
        onSubmitEditing={() => passwordRef.current?.focus()}
      />
      <FormField
        inputRef={passwordRef}
        testID="register-password"
        label="Password"
        value={reg.password}
        onChangeText={reg.setPassword}
        secure
        autoComplete="new-password"
        returnKeyType="go"
        onSubmitEditing={reg.submitCredentials}
      />
      <PasswordRule met={reg.password.length >= MIN_PASSWORD} label={`At least ${MIN_PASSWORD} characters`} />
      {reg.error ? <Banner tone="error" testID="register-error">{reg.error}</Banner> : null}
      <Button testID="register-continue" label="Continue" onPress={reg.submitCredentials} loading={reg.loading} />
      <Text variant="caption" color={Colors.textSecondary} style={{ textAlign: 'center' }}>
        By continuing you agree to our{' '}
        <Text testID="register-terms" variant="caption" color={Colors.accent} onPress={() => router.push('/legal/terms')} {...ui('link')}>
          Terms of Service
        </Text>{' '}
        and{' '}
        <Text testID="register-privacy" variant="caption" color={Colors.accent} onPress={() => router.push('/legal/privacy')} {...ui('link')}>
          Privacy Policy
        </Text>
        .
      </Text>
      <Button testID="register-have-account" label="Already have an account?" onPress={() => router.push('/(auth)/login')} variant="ghost" />
    </AuthScreen>
  );
}
