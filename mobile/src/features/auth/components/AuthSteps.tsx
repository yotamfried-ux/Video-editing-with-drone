import React from 'react';
import { StyleSheet, View } from 'react-native';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { Text } from '@/shared/components/Text';
import { ui } from '@/shared/lib/ui';
import { Colors, Radius, Spacing } from '@/shared/constants/theme';

/** Where the person is in a short process: the names of the steps, not only dots. */
export function AuthSteps({ steps, current }: { steps: readonly string[]; current: number }) {
  return (
    <View style={styles.row} accessibilityLabel={`Step ${current + 1} of ${steps.length}: ${steps[current]}`}>
      {steps.map((label, i) => {
        const now = i === current;
        const done = i < current;
        return (
          <View key={label} style={[styles.step, now && styles.now]} {...ui('state')}>
            <View style={[styles.mark, now && styles.markNow, done && styles.markDone]} {...ui('state')}>
              {done
                ? <MaterialCommunityIcons name="check" size={14} color={Colors.background} />
                : <Text variant="caption" color={now ? Colors.background : Colors.textSecondary}>{i + 1}</Text>}
            </View>
            <Text variant="caption" color={now ? Colors.textPrimary : Colors.textSecondary}>{label}</Text>
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', gap: Spacing.sm, marginBottom: Spacing.lg },
  step: {
    flex: 1, alignItems: 'center', gap: Spacing.xs, paddingVertical: Spacing.sm, borderRadius: Radius.md,
    borderWidth: 1, borderColor: 'transparent',
  },
  now: { backgroundColor: Colors.card, borderColor: Colors.cardBorder },
  mark: { width: 24, height: 24, borderRadius: 12, alignItems: 'center', justifyContent: 'center', backgroundColor: Colors.card },
  markNow: { backgroundColor: Colors.accent },
  markDone: { backgroundColor: Colors.success },
});
