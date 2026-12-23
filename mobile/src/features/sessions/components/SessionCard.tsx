import React from 'react';
import { View, StyleSheet } from 'react-native';
import { Text } from '@/shared/components/Text';
import { Colors, Spacing } from '@/shared/constants/theme';

interface Props {
  recording_date: string;
  sport: string;
  reelCount: number;
}

export function SessionCard({ recording_date, sport, reelCount }: Props) {
  // A plain YYYY-MM-DD is a calendar day, not midnight UTC: parsed as UTC it shows the day before west of Greenwich.
  const [y, m, d] = recording_date.slice(0, 10).split('-').map(Number);
  const date = new Date(y, m - 1, d).toLocaleDateString('en-US', {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
  });
  return (
    <View style={styles.header}>
      <Text variant="headline">{date}</Text>
      <Text variant="caption" color={Colors.textSecondary}>
        {sport ? sport[0].toUpperCase() + sport.slice(1) : 'Session'} · {reelCount} clip{reelCount !== 1 ? 's' : ''}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  header: {
    paddingVertical: Spacing.md,
  },
});
