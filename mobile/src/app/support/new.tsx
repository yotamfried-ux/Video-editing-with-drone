import React, { useState } from 'react';
import {
  View,
  StyleSheet,
  KeyboardAvoidingView,
  Platform,
} from 'react-native';
import { useRouter } from 'expo-router';
import { hapticSuccess } from '@/shared/lib/haptics';
import { showAlert } from '@/shared/lib/alert';
import { SafeArea } from '@/shared/components/SafeArea';
import { Text } from '@/shared/components/Text';
import { Button } from '@/shared/components/Button';
import { Spacer } from '@/shared/components/Spacer';
import { FormField } from '@/shared/components/FormField';
import { authedFetch } from '@/shared/lib/authedFetch';
import { Colors, Spacing } from '@/shared/constants/theme';

export default function NewSupportTicketScreen() {
  const router = useRouter();
  const [message, setMessage] = useState('');
  const [sending, setSending] = useState(false);

  const submit = async () => {
    if (!message.trim()) return;
    setSending(true);
    try {
      await authedFetch<{ data: { id: string; user_id: string; message: string } | null }>(
        '/api/support/tickets',
        {
          method: 'POST',
          body: JSON.stringify({ message: message.trim() }),
        }
      );
    } catch (err) {
      setSending(false);
      showAlert('Could not send', err instanceof Error ? err.message : 'Please try again.');
      return;
    }
    setSending(false);
    await hapticSuccess();
    showAlert('Sent!', "We received your message and will reply soon.", [
      { text: 'OK', onPress: () => router.back() },
    ]);
  };

  return (
    <SafeArea width="form">
      <KeyboardAvoidingView
        behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
        style={styles.container}
      >
        <Text variant="display">Contact Support</Text>
        <Text variant="body" color={Colors.textSecondary}>
          Having an issue? Tell us what happened and we'll get back to you in the app.
        </Text>
        <Spacer size={Spacing.lg} />
        <FormField
          testID="support-message-input"
          label="What happened?"
          value={message}
          onChangeText={setMessage}
          autoCapitalize="sentences"
          multiline
          maxLength={2000}
          hint={`${message.length} / 2000`}
        />
        <Spacer size={Spacing.lg} />
        <Button testID="support-send" label="Send Message" onPress={submit} loading={sending} disabled={!message.trim()} icon="send" />
        <Spacer size={Spacing.sm} />
        <Button testID="support-cancel" label="Cancel" onPress={() => router.back()} variant="ghost" />
      </KeyboardAvoidingView>
    </SafeArea>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, padding: Spacing.xl, justifyContent: 'center' },
});
