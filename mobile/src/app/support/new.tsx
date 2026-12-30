import React, { useState } from 'react';
import {
  ScrollView,
  View,
  StyleSheet,
} from 'react-native';
import { useRouter } from 'expo-router';
import { showAlert } from '@/shared/lib/alert';
import { showToast } from '@/shared/lib/toast';
import { goBack } from '@/shared/lib/goBack';
import { ui } from '@/shared/lib/ui';
import { ScreenHeader } from '@/shared/components/ScreenHeader';
import { SafeArea } from '@/shared/components/SafeArea';
import { Text } from '@/shared/components/Text';
import { Button } from '@/shared/components/Button';
import { Spacer } from '@/shared/components/Spacer';
import { FormField } from '@/shared/components/FormField';
import { authedFetch } from '@/shared/lib/authedFetch';
import { Colors, Spacing } from '@/shared/constants/theme';

export default function NewSupportTicketScreen() {
  const router = useRouter();
  const leave = () => goBack(router, '/(tabs)/profile');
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
    showToast('Sent. We will reply soon by e-mail.');
    leave();
  };

  return (
    <SafeArea width="form">
      <ScreenHeader onBack={leave} />
      <ScrollView contentContainerStyle={styles.container} keyboardShouldPersistTaps="handled">
        <View {...ui('enter')}>
        <Text variant="display">Contact Support</Text>
        <Text variant="body" color={Colors.textSecondary}>
          Having an issue? Tell us what happened and we'll reply by e-mail.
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
        <Button testID="support-cancel" label="Cancel" onPress={leave} variant="ghost" />
        </View>
      </ScrollView>
    </SafeArea>
  );
}

const styles = StyleSheet.create({
  container: { flexGrow: 1, padding: Spacing.lg, justifyContent: 'center' },
});
