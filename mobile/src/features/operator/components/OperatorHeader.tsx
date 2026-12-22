import React from 'react';
import { Platform, StyleSheet, View } from 'react-native';
import { Text } from '@/shared/components/Text';
import { Button } from '@/shared/components/Button';
import { Colors, Spacing } from '@/shared/constants/theme';

interface Props {
  title: string;
  subtitle: string;
  onRefresh: () => void;
  refreshing?: boolean;
}

/** Title of an operator list. A browser has no pull-to-refresh, so there the same action is a button. */
export function OperatorHeader({ title, subtitle, onRefresh, refreshing }: Props) {
  const web = Platform.OS === 'web';
  return (
    <View style={styles.row}>
      <View style={styles.text}>
        <Text variant="display">{title}</Text>
        <Text variant="caption" color={Colors.textSecondary}>{web ? subtitle : `${subtitle} · pull to refresh`}</Text>
      </View>
      {web ? (
        <Button testID="operator-refresh" label="Refresh" icon="refresh" variant="secondary" loading={refreshing} onPress={onRefresh} style={styles.button} />
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: Spacing.md },
  text: { flex: 1 },
  button: { minHeight: 44, paddingHorizontal: Spacing.md },
});
