import React from 'react';
import { StyleSheet } from 'react-native';
import { Card } from '@/shared/components/Card';
import { Text } from '@/shared/components/Text';
import { Button } from '@/shared/components/Button';
import { Colors, Spacing } from '@/shared/constants/theme';

/** A failed request, with its reason and a retry. Never shown as "nothing here". */
export function LoadErrorCard({ title, message, onRetry }: { title: string; message: string; onRetry: () => void }) {
  return (
    <Card bordered style={styles.card}>
      <Text testID="operator-load-error" variant="title">{title}</Text>
      <Text variant="caption" color={Colors.textSecondary}>{message}</Text>
      <Button label="Try Again" variant="secondary" onPress={onRetry} style={styles.button} />
    </Card>
  );
}

const styles = StyleSheet.create({
  card: { gap: Spacing.sm, borderColor: Colors.danger },
  button: { alignSelf: 'flex-start', minHeight: 44 },
});
