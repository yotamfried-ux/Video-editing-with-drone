import React from 'react';
import { StyleSheet, View } from 'react-native';
import { Text } from '@/shared/components/Text';
import { Button } from '@/shared/components/Button';
import { Colors, Spacing } from '@/shared/constants/theme';

interface Props {
  title: string;
  subtitle: string;
  onRefresh: () => void;
  refreshing?: boolean;
}

/** Title of an operator list. */
export function OperatorHeader({ title, subtitle, onRefresh, refreshing }: Props) {
  return (
    <View style={styles.row}>
      <View style={styles.text}>
        <Text variant="display">{title}</Text>
        <Text variant="caption" color={Colors.textSecondary}>{subtitle}</Text>
      </View>
      <Button testID="operator-refresh" label="Refresh" icon="refresh" variant="secondary" loading={refreshing} onPress={onRefresh} style={styles.button} />
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: Spacing.md },
  text: { flex: 1 },
  button: { minHeight: 44, paddingHorizontal: Spacing.md },
});
