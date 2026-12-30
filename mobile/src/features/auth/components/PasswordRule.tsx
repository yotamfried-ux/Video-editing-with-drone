import React from 'react';
import { StyleSheet, View } from 'react-native';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { Text } from '@/shared/components/Text';
import { ui } from '@/shared/lib/ui';
import { Colors, Spacing } from '@/shared/constants/theme';

/** A requirement that is ticked while typing, so it is known before the button is pressed. */
export function PasswordRule({ met, label }: { met: boolean; label: string }) {
  return (
    <View style={styles.row} accessibilityLabel={`${label}: ${met ? 'met' : 'not yet'}`}>
      <View style={[styles.mark, met && styles.met]} {...ui('state')}>
        {met ? <MaterialCommunityIcons name="check" size={14} color={Colors.background} /> : null}
      </View>
      <Text variant="caption" color={met ? Colors.textPrimary : Colors.textSecondary}>{label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: Spacing.sm },
  mark: { width: 20, height: 20, borderRadius: 10, borderWidth: 1.5, borderColor: Colors.textSecondary, alignItems: 'center', justifyContent: 'center' },
  met: { backgroundColor: Colors.success, borderColor: Colors.success },
});
