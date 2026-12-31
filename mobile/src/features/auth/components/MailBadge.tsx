import React from 'react';
import { StyleSheet, View } from 'react-native';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { ui } from '@/shared/lib/ui';
import { Colors, Spacing } from '@/shared/constants/theme';

export function MailBadge({ done }: { done?: boolean }) {
  return (
    <View style={[styles.badge, done && { backgroundColor: Colors.success }]} {...ui('pop')}>
      <MaterialCommunityIcons name={done ? 'check-bold' : 'email-fast-outline'} size={32} color={Colors.background} />
    </View>
  );
}

const styles = StyleSheet.create({
  badge: {
    width: 64, height: 64, borderRadius: 32, alignSelf: 'center', alignItems: 'center', justifyContent: 'center',
    backgroundColor: Colors.accent, marginBottom: Spacing.sm,
  },
});
