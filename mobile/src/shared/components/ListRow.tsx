import React from 'react';
import { StyleSheet, Pressable, View } from 'react-native';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { Text } from './Text';
import { ui } from '@/shared/lib/ui';
import { Colors, Radius, Spacing } from '../constants/theme';

interface Props {
  icon: React.ComponentProps<typeof MaterialCommunityIcons>['name'];
  label: string;
  onPress: () => void;
  testID?: string;
}

/** A navigation row: what it opens on the left, a chevron that says it opens something on the right. */
export function ListRow({ icon, label, onPress, testID }: Props) {
  return (
    <Pressable testID={testID} onPress={onPress} style={styles.row} accessibilityRole="button" {...ui('press')}>
      <MaterialCommunityIcons name={icon} size={22} color={Colors.accent} />
      <View style={styles.label}><Text variant="body">{label}</Text></View>
      <MaterialCommunityIcons name="chevron-right" size={22} color={Colors.textSecondary} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: Spacing.md, minHeight: 48, paddingVertical: Spacing.sm, paddingHorizontal: Spacing.sm, marginHorizontal: -Spacing.sm, borderRadius: Radius.md },
  label: { flex: 1 },
});
