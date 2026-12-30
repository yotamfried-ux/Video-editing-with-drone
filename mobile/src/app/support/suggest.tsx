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

export default function SuggestScreen() {
  const router = useRouter();
  const leave = () => goBack(router, '/(tabs)/profile');
  const [message, setMessage] = useState('');
  const [sending, setSending] = useState(false);

  const submit = async () => {
    if (!message.trim()) return;
    setSending(true);
    try {
      await authedFetch<{ data: { id: string; user_id: string; message: string } | null }>(
        '/api/support/suggestions',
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
    showToast('Thank you! Your suggestion was sent.');
    leave();
  };

  return (
    <SafeArea width="form">
      <ScreenHeader onBack={leave} />
      <ScrollView contentContainerStyle={styles.container} keyboardShouldPersistTaps="handled">
        <View {...ui('enter')}>
        <Text variant="display">Suggest an Improvement</Text>
        <Text variant="body" color={Colors.textSecondary}>
          Tell us how we can make your highlight clips even better.
        </Text>
        <Spacer size={Spacing.lg} />
        <FormField
          testID="suggestion-message-input"
          label="Your idea"
          value={message}
          onChangeText={setMessage}
          autoCapitalize="sentences"
          multiline
          maxLength={2000}
          hint={`${message.length} / 2000`}
        />
        <Spacer size={Spacing.lg} />
        <Button testID="suggestion-send" label="Send Suggestion" onPress={submit} loading={sending} disabled={!message.trim()} icon="send" />
        <Spacer size={Spacing.sm} />
        <Button testID="suggestion-cancel" label="Cancel" onPress={leave} variant="ghost" />
        </View>
      </ScrollView>
    </SafeArea>
  );
}

const styles = StyleSheet.create({
  container: { flexGrow: 1, padding: Spacing.lg, justifyContent: 'center' },
});
